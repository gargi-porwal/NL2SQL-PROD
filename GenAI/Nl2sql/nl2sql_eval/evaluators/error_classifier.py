"""Automatic 14-category SQL failure classifier and frequency aggregator."""

from __future__ import annotations

from collections import Counter
from typing import Any, Dict, List, Optional

from nl2sql_eval.evaluators.correctness import SQLCorrectnessReport
from nl2sql_eval.evaluators.intent import IntentAlignmentReport
from nl2sql_eval.evaluators.retrieval import RetrievalEvaluationReport

FAILURE_CATEGORIES = [
    "Wrong table retrieval",
    "Wrong column retrieval",
    "Missing join",
    "Incorrect join",
    "Incorrect aggregation",
    "Incorrect filter",
    "Incorrect date range",
    "Incorrect GROUP BY",
    "Incorrect sorting",
    "Incorrect LIMIT",
    "SQL syntax error",
    "SQL execution error",
    "Result mismatch",
    "Incorrect interpretation",
]


def classify_failures(
    correctness: SQLCorrectnessReport,
    intent: IntentAlignmentReport,
    retrieval: Optional[RetrievalEvaluationReport] = None,
) -> Dict[str, Any]:
    """Classify any failure causes deterministically into the 14 canonical categories."""
    categories: List[str] = []
    evidence: List[str] = []

    is_passing = correctness.execution_accuracy and intent.overall_score >= 90.0
    if is_passing:
        return {
            "has_failure": False,
            "primary_category": None,
            "categories": [],
            "evidence": [],
        }

    # 1. Syntax / Execution errors
    if not correctness.syntax_valid:
        categories.append("SQL syntax error")
        evidence.append(f"SQLite syntax check failed: {correctness.syntax_error}")
    elif not correctness.execution_succeeded:
        categories.append("SQL execution error")
        evidence.append(f"SQLite execution failed: {correctness.syntax_error}")

    # 2. Retrieval failures (when retrieval metrics show missing ground-truth tables/columns)
    if retrieval is not None:
        reranked = retrieval.strategies.get("reranked")
        if reranked is not None:
            if reranked.table_recall_at_k < 100.0:
                categories.append("Wrong table retrieval")
                evidence.append(
                    f"Reranked Table Recall@{reranked.k} was {reranked.table_recall_at_k}%."
                )
            if reranked.column_recall_at_k < 100.0:
                categories.append("Wrong column retrieval")
                evidence.append(
                    f"Reranked Column Recall@{reranked.k} was {reranked.column_recall_at_k}%."
                )

    dims = intent.dimension_scores
    missing_text = " ".join(intent.missing_requirements).lower()
    incorrect_text = " ".join(intent.incorrect_requirements).lower()

    # 3. Table/Column selection failures from SQL itself
    if dims.get("table_selection_correctness", 100.0) < 100.0 and "Wrong table retrieval" not in categories:
        categories.append("Wrong table retrieval")
        evidence.append(f"Table selection scored {dims['table_selection_correctness']}.")
    if dims.get("column_selection_correctness", 100.0) < 90.0 and "Wrong column retrieval" not in categories:
        categories.append("Wrong column retrieval")
        evidence.append(f"Column selection scored {dims['column_selection_correctness']}.")

    # 4. Join failures
    if dims.get("join_correctness", 100.0) < 100.0:
        if "missing" in missing_text and "join" in missing_text:
            categories.append("Missing join")
            evidence.append("Required JOIN clause is missing.")
        else:
            categories.append("Incorrect join")
            evidence.append(f"Join correctness scored {dims['join_correctness']}.")

    # 5. Aggregation / Metric failures
    if dims.get("aggregation_correctness", 100.0) < 100.0 or dims.get("metric_correctness", 100.0) < 85.0:
        categories.append("Incorrect aggregation")
        evidence.append(
            f"Aggregation ({dims.get('aggregation_correctness')}) / Metric ({dims.get('metric_correctness')}) mismatch."
        )

    # 6. Date range failures
    if dims.get("date_range_correctness", 100.0) < 100.0:
        categories.append("Incorrect date range")
        evidence.append(f"Date range correctness scored {dims['date_range_correctness']}.")

    # 7. Filter failures
    if dims.get("filter_correctness", 100.0) < 100.0:
        categories.append("Incorrect filter")
        evidence.append(f"Filter correctness scored {dims['filter_correctness']}.")

    # 8. GROUP BY failures
    if dims.get("grouping_correctness", 100.0) < 100.0:
        categories.append("Incorrect GROUP BY")
        evidence.append(f"Grouping correctness scored {dims['grouping_correctness']}.")

    # 9. Sorting failures
    if dims.get("sorting_correctness", 100.0) < 100.0:
        categories.append("Incorrect sorting")
        evidence.append(f"Sorting correctness scored {dims['sorting_correctness']}.")

    # 10. LIMIT failures
    if dims.get("limit_correctness", 100.0) < 100.0:
        categories.append("Incorrect LIMIT")
        evidence.append(f"Limit correctness scored {dims['limit_correctness']}.")

    # 11. Result mismatch
    if correctness.execution_succeeded and not correctness.execution_accuracy:
        categories.append("Result mismatch")
        if correctness.result_comparison:
            evidence.extend(correctness.result_comparison.notes)

    # 12. Catch-all semantic misinterpretation if intent alignment low or only Result mismatch without clause error
    if intent.overall_score < 70.0 or (
        not categories and not correctness.execution_accuracy
    ):
        categories.append("Incorrect interpretation")
        if incorrect_text:
            evidence.append("Semantic interpretation diverged from expected question intent.")

    # Preserve order without duplicates
    deduped: List[str] = []
    for c in categories:
        if c not in deduped:
            deduped.append(c)

    return {
        "has_failure": len(deduped) > 0,
        "primary_category": deduped[0] if deduped else None,
        "categories": deduped,
        "evidence": evidence,
    }


def aggregate_failure_frequencies(case_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Aggregate and sort failure categories by frequency across evaluated cases."""
    counts: Counter = Counter()
    total_failed_cases = 0
    for case in case_results:
        failure = case.get("failure_classification") or {}
        if failure.get("has_failure"):
            total_failed_cases += 1
            for cat in failure.get("categories", []):
                counts[cat] += 1

    ranked = []
    for cat, cnt in counts.most_common():
        pct = round(100.0 * cnt / max(total_failed_cases, 1), 2)
        ranked.append(
            {
                "category": cat,
                "count": cnt,
                "percentage_of_failures": pct,
            }
        )
    return ranked
