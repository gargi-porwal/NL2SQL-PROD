"""SQL correctness evaluator: exact match, syntax, execution, structure, and test suite."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from nl2sql_eval.db.executor import ExecutionResult, SafeSQLExecutor, SafetyReport, analyze_sql_safety
from nl2sql_eval.evaluators.result import ResultComparison, compare_results
from nl2sql_eval.sql_parser import ParsedSQL, parse_sql


@dataclass
class SQLCorrectnessReport:
    """Comprehensive SQL correctness evaluation output."""

    normalized_exact_match: bool
    syntax_valid: bool
    syntax_error: Optional[str]
    execution_succeeded: bool
    execution_accuracy: bool
    execution_score: float  # 0-100
    structural_similarity: float  # 0-100
    structural_breakdown: Dict[str, float]
    result_comparison: Optional[ResultComparison]
    test_suite_accuracy: Optional[float]  # 0-100 or None if disabled
    test_suite_passed: Optional[bool]
    test_suite_details: List[Dict[str, Any]] = field(default_factory=list)
    safety: Optional[SafetyReport] = None
    reference_latency_ms: float = 0.0
    generated_latency_ms: float = 0.0
    normalized_reference_sql: str = ""
    normalized_generated_sql: str = ""

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        return data


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _normalize_predicate(pred: str) -> str:
    """Normalize whitespace, quotes, and <> -> != inside a predicate for structural comparison."""
    p = re.sub(r"\s+", " ", pred.strip()).lower()
    p = p.replace("<>", "!=")
    return p


def compute_structural_similarity(
    ref_parsed: ParsedSQL, gen_parsed: ParsedSQL
) -> tuple[float, Dict[str, float]]:
    """Compute clause-by-clause AST/structural similarity (0-100) independent of aliases/formatting."""
    if not gen_parsed.normalized_sql:
        return 0.0, {
            "tables": 0.0,
            "columns": 0.0,
            "joins": 0.0,
            "predicates": 0.0,
            "aggregations": 0.0,
            "group_by": 0.0,
            "order_by": 0.0,
            "limit": 0.0,
            "query_shape": 0.0,
        }

    tbl_sim = _jaccard(set(ref_parsed.tables), set(gen_parsed.tables))
    col_sim = _jaccard(set(ref_parsed.columns), set(gen_parsed.columns))

    ref_joins = {
        f"{j['join_type']}:{tuple(sorted([j['left_table'], j['right_table']]))}"
        for j in ref_parsed.joins
    }
    gen_joins = {
        f"{j['join_type']}:{tuple(sorted([j['left_table'], j['right_table']]))}"
        for j in gen_parsed.joins
    }
    join_sim = _jaccard(ref_joins, gen_joins)

    ref_preds = {_normalize_predicate(p) for p in ref_parsed.where_predicates + ref_parsed.having_predicates}
    gen_preds = {_normalize_predicate(p) for p in gen_parsed.where_predicates + gen_parsed.having_predicates}
    pred_sim = _jaccard(ref_preds, gen_preds)

    ref_aggs = set(ref_parsed.aggregations) | set(ref_parsed.window_functions)
    gen_aggs = set(gen_parsed.aggregations) | set(gen_parsed.window_functions)
    agg_sim = _jaccard(ref_aggs, gen_aggs)

    grp_sim = _jaccard(set(ref_parsed.group_by), set(gen_parsed.group_by))

    ref_ord = {f"{o['column']}:{o['direction']}" for o in ref_parsed.order_by}
    gen_ord = {f"{o['column']}:{o['direction']}" for o in gen_parsed.order_by}
    ord_sim = _jaccard(ref_ord, gen_ord)

    if ref_parsed.limit is None and gen_parsed.limit is None:
        lim_sim = 1.0
    elif ref_parsed.limit == gen_parsed.limit:
        lim_sim = 1.0
    else:
        lim_sim = 0.0

    # Query shape: subquery / CTE / window / distinct / null-handling flags
    shape_checks = [
        ref_parsed.has_subquery == gen_parsed.has_subquery or (ref_parsed.has_cte == gen_parsed.has_subquery),
        ref_parsed.has_window == gen_parsed.has_window,
        ref_parsed.has_null_handling == gen_parsed.has_null_handling,
        ref_parsed.has_distinct == gen_parsed.has_distinct,
    ]
    shape_sim = sum(1.0 for c in shape_checks if c) / len(shape_checks)

    weights = {
        "tables": 0.16,
        "columns": 0.16,
        "joins": 0.14,
        "predicates": 0.16,
        "aggregations": 0.12,
        "group_by": 0.10,
        "order_by": 0.06,
        "limit": 0.04,
        "query_shape": 0.06,
    }
    breakdown = {
        "tables": round(tbl_sim * 100.0, 2),
        "columns": round(col_sim * 100.0, 2),
        "joins": round(join_sim * 100.0, 2),
        "predicates": round(pred_sim * 100.0, 2),
        "aggregations": round(agg_sim * 100.0, 2),
        "group_by": round(grp_sim * 100.0, 2),
        "order_by": round(ord_sim * 100.0, 2),
        "limit": round(lim_sim * 100.0, 2),
        "query_shape": round(shape_sim * 100.0, 2),
    }
    total = sum(breakdown[k] * w for k, w in weights.items())
    return round(total, 2), breakdown


def evaluate_sql_correctness(
    reference_sql: str,
    generated_sql: str,
    executor: SafeSQLExecutor,
    order_relevant: bool = False,
    abs_tol: float = 1e-4,
    rel_tol: float = 1e-4,
    test_suite_db_paths: Optional[List[Path]] = None,
    ref_exec_cached: Optional[ExecutionResult] = None,
) -> SQLCorrectnessReport:
    """Evaluate generated SQL against reference SQL across syntax, execution, structure, and test suites."""
    ref_parsed = parse_sql(reference_sql)
    gen_parsed = parse_sql(generated_sql)

    exact_match = (
        bool(ref_parsed.normalized_sql)
        and ref_parsed.normalized_sql == gen_parsed.normalized_sql
    )
    safety = analyze_sql_safety(generated_sql)
    structural_sim, structural_breakdown = compute_structural_similarity(
        ref_parsed, gen_parsed
    )

    ref_exec = ref_exec_cached or executor.execute(reference_sql)
    gen_exec = executor.execute(generated_sql)

    if not gen_exec.success:
        return SQLCorrectnessReport(
            normalized_exact_match=exact_match,
            syntax_valid=gen_exec.syntax_valid,
            syntax_error=gen_exec.error,
            execution_succeeded=False,
            execution_accuracy=False,
            execution_score=0.0,
            structural_similarity=structural_sim,
            structural_breakdown=structural_breakdown,
            result_comparison=None,
            test_suite_accuracy=0.0 if test_suite_db_paths else None,
            test_suite_passed=False if test_suite_db_paths else None,
            test_suite_details=[],
            safety=safety,
            reference_latency_ms=ref_exec.latency_ms,
            generated_latency_ms=gen_exec.latency_ms,
            normalized_reference_sql=ref_parsed.normalized_sql,
            normalized_generated_sql=gen_parsed.normalized_sql,
        )

    result_cmp = compare_results(
        expected_columns=ref_exec.columns,
        expected_rows=ref_exec.rows,
        generated_columns=gen_exec.columns,
        generated_rows=gen_exec.rows,
        order_relevant=order_relevant,
        abs_tol=abs_tol,
        rel_tol=rel_tol,
    )

    # Test Suite Accuracy across additional snapshot variants
    ts_accuracy: Optional[float] = None
    ts_passed: Optional[bool] = None
    ts_details: List[Dict[str, Any]] = []
    if test_suite_db_paths:
        passed_suites = 0
        # Include canonical snapshot as suite 0 + all variant snapshots
        total_suites = 1 + len(test_suite_db_paths)
        if result_cmp.execution_accuracy:
            passed_suites += 1
        ts_details.append(
            {
                "snapshot": executor.db_path.name,
                "passed": result_cmp.execution_accuracy,
                "score": result_cmp.result_correctness_score,
            }
        )
        for suite_path in test_suite_db_paths:
            suite_exec = SafeSQLExecutor(suite_path, timeout_seconds=executor.timeout_seconds)
            s_ref = suite_exec.execute(reference_sql)
            s_gen = suite_exec.execute(generated_sql)
            if s_ref.success and s_gen.success:
                s_cmp = compare_results(
                    expected_columns=s_ref.columns,
                    expected_rows=s_ref.rows,
                    generated_columns=s_gen.columns,
                    generated_rows=s_gen.rows,
                    order_relevant=order_relevant,
                    abs_tol=abs_tol,
                    rel_tol=rel_tol,
                )
                ok = s_cmp.execution_accuracy
                sc = s_cmp.result_correctness_score
            else:
                ok = False
                sc = 0.0
            if ok:
                passed_suites += 1
            ts_details.append(
                {
                    "snapshot": suite_path.name,
                    "passed": ok,
                    "score": sc,
                    "error": None if s_gen.success else s_gen.error,
                }
            )
        ts_accuracy = round(100.0 * passed_suites / total_suites, 2)
        ts_passed = passed_suites == total_suites

    exec_score = 100.0 if result_cmp.execution_accuracy else result_cmp.result_similarity

    return SQLCorrectnessReport(
        normalized_exact_match=exact_match,
        syntax_valid=True,
        syntax_error=None,
        execution_succeeded=True,
        execution_accuracy=result_cmp.execution_accuracy,
        execution_score=round(exec_score, 2),
        structural_similarity=structural_sim,
        structural_breakdown=structural_breakdown,
        result_comparison=result_cmp,
        test_suite_accuracy=ts_accuracy,
        test_suite_passed=ts_passed,
        test_suite_details=ts_details,
        safety=safety,
        reference_latency_ms=ref_exec.latency_ms,
        generated_latency_ms=gen_exec.latency_ms,
        normalized_reference_sql=ref_parsed.normalized_sql,
        normalized_generated_sql=gen_parsed.normalized_sql,
    )
