"""Evaluation modules for NL2SQL."""

from nl2sql_eval.evaluators.composite import CompositeScoreReport, compute_composite_score
from nl2sql_eval.evaluators.correctness import (
    SQLCorrectnessReport,
    compute_structural_similarity,
    evaluate_sql_correctness,
)
from nl2sql_eval.evaluators.error_classifier import (
    FAILURE_CATEGORIES,
    aggregate_failure_frequencies,
    classify_failures,
)
from nl2sql_eval.evaluators.intent import (
    IntentAlignmentReport,
    RequirementCheck,
    evaluate_intent_alignment,
)
from nl2sql_eval.evaluators.llm_judge import (
    LLMJudgeResult,
    build_judge_prompt,
    evaluate_with_gemini_judge,
    validate_judge_payload,
)
from nl2sql_eval.evaluators.result import ResultComparison, compare_results
from nl2sql_eval.evaluators.retrieval import (
    RetrievalEvaluationReport,
    RetrievalStrategyMetrics,
    SchemaRetrieverSuite,
    evaluate_retrieval,
)

__all__ = [
    "CompositeScoreReport",
    "compute_composite_score",
    "SQLCorrectnessReport",
    "compute_structural_similarity",
    "evaluate_sql_correctness",
    "FAILURE_CATEGORIES",
    "aggregate_failure_frequencies",
    "classify_failures",
    "IntentAlignmentReport",
    "RequirementCheck",
    "evaluate_intent_alignment",
    "LLMJudgeResult",
    "build_judge_prompt",
    "evaluate_with_gemini_judge",
    "validate_judge_payload",
    "ResultComparison",
    "compare_results",
    "RetrievalEvaluationReport",
    "RetrievalStrategyMetrics",
    "SchemaRetrieverSuite",
    "evaluate_retrieval",
]
