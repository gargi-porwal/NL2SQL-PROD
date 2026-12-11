"""Full dataset evaluation runner and before/after run comparison engine."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from nl2sql_eval.config import EvalConfig
from nl2sql_eval.dataset.golden_dataset import GoldenQuestion, load_golden_dataset
from nl2sql_eval.db.executor import SafeSQLExecutor
from nl2sql_eval.db.seed import build_test_suite_databases, ensure_snapshot_db
from nl2sql_eval.evaluators.composite import compute_composite_score
from nl2sql_eval.evaluators.correctness import evaluate_sql_correctness
from nl2sql_eval.evaluators.error_classifier import aggregate_failure_frequencies, classify_failures
from nl2sql_eval.evaluators.intent import evaluate_intent_alignment
from nl2sql_eval.evaluators.llm_judge import evaluate_with_gemini_judge
from nl2sql_eval.evaluators.retrieval import SchemaRetrieverSuite, evaluate_retrieval
from nl2sql_eval.storage.store import EvaluationStore


def evaluate_single_case(
    question: GoldenQuestion,
    generated_sql: str,
    config: EvalConfig,
    executor: SafeSQLExecutor,
    test_suite_db_paths: Optional[List[Path]] = None,
    retriever: Optional[SchemaRetrieverSuite] = None,
    include_retrieval: bool = True,
) -> Dict[str, Any]:
    """Run all evaluation dimensions on a single NL2SQL question + generated SQL pair."""
    order_relevant = bool(
        question.expected_order_by
        or question.expected_intent.get("order_relevant", False)
    )

    correctness = evaluate_sql_correctness(
        reference_sql=question.reference_sql,
        generated_sql=generated_sql,
        executor=executor,
        order_relevant=order_relevant,
        abs_tol=config.float_abs_tol,
        rel_tol=config.float_rel_tol,
        test_suite_db_paths=test_suite_db_paths if config.enable_test_suite else None,
    )

    intent = evaluate_intent_alignment(
        question=question,
        generated_sql=generated_sql,
        weights=config.intent_weights,
    )

    retrieval = (
        evaluate_retrieval(question=question, k=config.retrieval_k, retriever=retriever)
        if include_retrieval
        else None
    )

    # Actual generated result preview for inspector and LLM judge
    gen_exec = executor.execute(generated_sql)
    generated_result = {
        "columns": gen_exec.columns,
        "rows": [list(r) for r in gen_exec.rows],
        "row_count": gen_exec.row_count,
        "error": gen_exec.error,
    }

    llm_judge = None
    if config.enable_llm_judge:
        llm_judge = evaluate_with_gemini_judge(
            question=question,
            generated_sql=generated_sql,
            generated_result=generated_result,
            reference_result=question.expected_result,
            api_key=config.gemini_api_key,
            judge_model=config.gemini_judge_model,
            temperature=config.gemini_temperature,
            generator_model=config.generator_model,
            provider=config.judge_provider,
            deepseek_api_key=config.deepseek_api_key,
            deepseek_base_url=config.deepseek_base_url,
            deepseek_model=config.deepseek_model,
        )

    result_quality = (
        correctness.result_comparison.result_correctness_score
        if correctness.result_comparison is not None
        else 0.0
    )

    composite = compute_composite_score(
        execution_correctness=correctness.execution_score,
        intent_alignment=intent.overall_score,
        schema_retrieval_quality=retrieval.schema_retrieval_quality if retrieval else None,
        sql_structural_correctness=correctness.structural_similarity,
        result_quality=result_quality,
        sql_safety=correctness.safety.score if correctness.safety else None,
        weights=config.composite_weights,
    )

    failure_cls = classify_failures(
        correctness=correctness,
        intent=intent,
        retrieval=retrieval,
    )

    return {
        "question_id": question.question_id,
        "natural_language_question": question.natural_language_question,
        "difficulty_level": question.difficulty_level,
        "evaluation_category": question.evaluation_category,
        "expected_intent": question.expected_intent,
        "reference_sql": question.reference_sql,
        "generated_sql": generated_sql,
        "expected_result": question.expected_result,
        "generated_result": generated_result,
        "correctness": correctness.to_dict(),
        "intent": intent.to_dict(),
        "retrieval": retrieval.to_dict() if retrieval else None,
        "llm_judge": llm_judge.to_dict() if llm_judge else None,
        "composite": composite.to_dict(),
        "failure_classification": failure_cls,
    }


def _avg(values: List[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def summarize_run(cases: List[Dict[str, Any]], config: EvalConfig) -> Dict[str, Any]:
    """Compute aggregate KPI summary, retrieval strategy comparisons, and failure frequencies."""
    total = len(cases)
    if total == 0:
        return {"total_questions": 0}

    exec_accs = [100.0 if c["correctness"]["execution_accuracy"] else 0.0 for c in cases]
    exact_matches = [100.0 if c["correctness"]["normalized_exact_match"] else 0.0 for c in cases]
    syntax_valids = [100.0 if c["correctness"]["syntax_valid"] else 0.0 for c in cases]
    struct_sims = [c["correctness"]["structural_similarity"] for c in cases]
    intent_scores = [c["intent"]["overall_score"] for c in cases]
    result_scores = [
        c["correctness"]["result_comparison"]["result_correctness_score"]
        if c["correctness"]["result_comparison"]
        else 0.0
        for c in cases
    ]
    latencies = [c["correctness"]["generated_latency_ms"] for c in cases]
    failed_count = sum(1 for c in cases if c["failure_classification"]["has_failure"])

    ts_scores = [
        c["correctness"]["test_suite_accuracy"]
        for c in cases
        if c["correctness"]["test_suite_accuracy"] is not None
    ]

    comp_scores = [
        c["composite"]["composite_score"]
        for c in cases
        if c["composite"]["composite_score"] is not None
    ]
    comp_computable_all = len(comp_scores) == total

    judge_scores = [
        c["llm_judge"]["score"]
        for c in cases
        if c.get("llm_judge") and c["llm_judge"].get("score") is not None
    ]

    # Retrieval aggregation across BM25, Vector, RRF, Reranked
    retrieval_summary: Dict[str, Dict[str, float]] = {}
    for strat in ("bm25", "vector", "rrf", "reranked"):
        strat_items = [
            c["retrieval"]["strategies"][strat]
            for c in cases
            if c.get("retrieval") and strat in c["retrieval"]["strategies"]
        ]
        if strat_items:
            retrieval_summary[strat] = {
                "table_recall_at_k": _avg([x["table_recall_at_k"] for x in strat_items]),
                "table_precision_at_k": _avg([x["table_precision_at_k"] for x in strat_items]),
                "column_recall_at_k": _avg([x["column_recall_at_k"] for x in strat_items]),
                "column_precision_at_k": _avg([x["column_precision_at_k"] for x in strat_items]),
                "mrr": _avg([x["mrr"] for x in strat_items]),
                "ndcg_at_k": _avg([x["ndcg_at_k"] for x in strat_items]),
                "join_path_accuracy": _avg([x["join_path_accuracy"] for x in strat_items]),
            }

    reranked_summary = retrieval_summary.get("reranked", {})

    # Breakdown by difficulty and category
    by_difficulty: Dict[str, Dict[str, Any]] = {}
    for diff in ("easy", "medium", "hard"):
        sub = [c for c in cases if c["difficulty_level"] == diff]
        if sub:
            by_difficulty[diff] = {
                "count": len(sub),
                "execution_accuracy": _avg([100.0 if x["correctness"]["execution_accuracy"] else 0.0 for x in sub]),
                "intent_alignment": _avg([x["intent"]["overall_score"] for x in sub]),
                "composite_score": _avg([x["composite"]["composite_score"] for x in sub if x["composite"]["composite_score"] is not None]),
            }

    by_category: Dict[str, Dict[str, Any]] = {}
    for cat in sorted({c["evaluation_category"] for c in cases}):
        sub = [c for c in cases if c["evaluation_category"] == cat]
        by_category[cat] = {
            "count": len(sub),
            "execution_accuracy": _avg([100.0 if x["correctness"]["execution_accuracy"] else 0.0 for x in sub]),
            "intent_alignment": _avg([x["intent"]["overall_score"] for x in sub]),
            "composite_score": _avg([x["composite"]["composite_score"] for x in sub if x["composite"]["composite_score"] is not None]),
        }

    # Component averages for composite display
    component_averages = {
        "execution_correctness": _avg([c["composite"]["components"]["execution_correctness"] for c in cases if c["composite"]["components"]["execution_correctness"] is not None]),
        "intent_alignment": _avg(intent_scores),
        "schema_retrieval_quality": _avg([c["composite"]["components"]["schema_retrieval_quality"] for c in cases if c["composite"]["components"]["schema_retrieval_quality"] is not None]),
        "sql_structural_correctness": _avg(struct_sims),
        "result_quality": _avg(result_scores),
        "sql_safety": _avg([c["composite"]["components"]["sql_safety"] for c in cases if c["composite"]["components"]["sql_safety"] is not None]),
    }

    return {
        "total_questions": total,
        "overall_composite_score": _avg(comp_scores) if comp_computable_all else None,
        "composite_computable": comp_computable_all,
        "composite_weights": dict(config.composite_weights),
        "component_averages": component_averages,
        "diagnostic_notice": "Internal diagnostic metric only; not a standardized industry benchmark.",
        "execution_accuracy": _avg(exec_accs),
        "exact_match_accuracy": _avg(exact_matches),
        "sql_validity": _avg(syntax_valids),
        "structural_similarity": _avg(struct_sims),
        "intent_alignment": _avg(intent_scores),
        "result_correctness": _avg(result_scores),
        "test_suite_accuracy": _avg(ts_scores) if ts_scores else None,
        "retrieval_recall": reranked_summary.get("table_recall_at_k", 0.0),
        "column_recall": reranked_summary.get("column_recall_at_k", 0.0),
        "retrieval_comparison": retrieval_summary,
        "llm_judge_score": _avg(judge_scores) if judge_scores else None,
        "llm_judge_enabled": config.enable_llm_judge,
        "average_latency_ms": round(sum(latencies) / total, 3),
        "failure_rate": round(100.0 * failed_count / total, 2),
        "failed_cases_count": failed_count,
        "passed_cases_count": total - failed_count,
        "failure_categories": aggregate_failure_frequencies(cases),
        "by_difficulty": by_difficulty,
        "by_category": by_category,
    }


def run_full_evaluation(
    sql_generator_fn: Callable[[GoldenQuestion], str],
    config: Optional[EvalConfig] = None,
    run_name: str = "Golden Dataset Evaluation",
    model_name: str = "nl2sql-improved-v2",
    prompt_version: str = "v2.0",
    store: Optional[EvaluationStore] = None,
    snapshot_db_path: Optional[Path] = None,
    question_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Execute and evaluate the golden dataset (or filtered subset) and persist the run."""
    cfg = config or EvalConfig(generator_model=model_name)
    cfg.validate()

    db_path = ensure_snapshot_db(snapshot_db_path)
    executor = SafeSQLExecutor(db_path, timeout_seconds=cfg.sql_timeout_seconds)
    test_suite_paths = build_test_suite_databases() if cfg.enable_test_suite else []
    retriever = SchemaRetrieverSuite()

    questions = load_golden_dataset(db_path, populate_results=True)
    if question_ids:
        id_set = {qid.upper() for qid in question_ids}
        questions = [q for q in questions if q.question_id.upper() in id_set]

    cases: List[Dict[str, Any]] = []
    for q in questions:
        gen_sql = sql_generator_fn(q)
        case = evaluate_single_case(
            question=q,
            generated_sql=gen_sql,
            config=cfg,
            executor=executor,
            test_suite_db_paths=test_suite_paths,
            retriever=retriever,
            include_retrieval=True,
        )
        cases.append(case)

    summary = summarize_run(cases, cfg)
    run_id = f"run_{uuid.uuid4().hex[:10]}"

    persisted_store = store or EvaluationStore()
    config_dict = {
        "float_abs_tol": cfg.float_abs_tol,
        "float_rel_tol": cfg.float_rel_tol,
        "retrieval_k": cfg.retrieval_k,
        "enable_test_suite": cfg.enable_test_suite,
        "enable_llm_judge": cfg.enable_llm_judge,
        "gemini_judge_model": cfg.gemini_judge_model,
        "composite_weights": cfg.composite_weights,
        "intent_weights": cfg.intent_weights,
    }
    persisted_store.save_run(
        run_id=run_id,
        run_name=run_name,
        model_name=model_name,
        prompt_version=prompt_version,
        config=config_dict,
        summary=summary,
        cases=cases,
        status="completed",
    )

    return {
        "run_id": run_id,
        "run_name": run_name,
        "model_name": model_name,
        "prompt_version": prompt_version,
        "config": config_dict,
        "summary": summary,
        "cases": cases,
    }


def compare_runs(run_a: Dict[str, Any], run_b: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two persisted evaluation runs (Before = run_a, After = run_b)."""
    sa = run_a.get("summary", {})
    sb = run_b.get("summary", {})

    metric_keys = [
        "overall_composite_score",
        "execution_accuracy",
        "exact_match_accuracy",
        "intent_alignment",
        "retrieval_recall",
        "column_recall",
        "sql_validity",
        "result_correctness",
        "structural_similarity",
        "average_latency_ms",
        "failure_rate",
    ]
    metric_deltas: Dict[str, Dict[str, Any]] = {}
    for k in metric_keys:
        va = sa.get(k)
        vb = sb.get(k)
        delta = round(vb - va, 2) if (va is not None and vb is not None) else None
        metric_deltas[k] = {"before": va, "after": vb, "delta": delta}

    cases_a = {c["question_id"]: c for c in run_a.get("cases", [])}
    cases_b = {c["question_id"]: c for c in run_b.get("cases", [])}

    improved: List[Dict[str, Any]] = []
    regressed: List[Dict[str, Any]] = []
    unchanged: List[Dict[str, Any]] = []

    for qid in sorted(set(cases_a.keys()) & set(cases_b.keys())):
        ca = cases_a[qid]
        cb = cases_b[qid]
        a_ok = bool(ca["correctness"]["execution_accuracy"])
        b_ok = bool(cb["correctness"]["execution_accuracy"])
        a_comp = ca["composite"]["composite_score"] or 0.0
        b_comp = cb["composite"]["composite_score"] or 0.0
        delta_comp = round(b_comp - a_comp, 2)
        entry = {
            "question_id": qid,
            "question": cb["natural_language_question"],
            "difficulty": cb["difficulty_level"],
            "category": cb["evaluation_category"],
            "before_exec": a_ok,
            "after_exec": b_ok,
            "before_composite": a_comp,
            "after_composite": b_comp,
            "delta_composite": delta_comp,
            "before_failure": ca["failure_classification"].get("primary_category"),
            "after_failure": cb["failure_classification"].get("primary_category"),
        }
        if (not a_ok and b_ok) or delta_comp >= 5.0:
            improved.append(entry)
        elif (a_ok and not b_ok) or delta_comp <= -5.0:
            regressed.append(entry)
        else:
            unchanged.append(entry)

    return {
        "before_run": {
            "run_id": run_a["run_id"],
            "run_name": run_a["run_name"],
            "model_name": run_a["model_name"],
            "prompt_version": run_a["prompt_version"],
        },
        "after_run": {
            "run_id": run_b["run_id"],
            "run_name": run_b["run_name"],
            "model_name": run_b["model_name"],
            "prompt_version": run_b["prompt_version"],
        },
        "metric_deltas": metric_deltas,
        "improved_count": len(improved),
        "regressed_count": len(regressed),
        "unchanged_count": len(unchanged),
        "improved_questions": improved,
        "regressed_questions": regressed,
    }
