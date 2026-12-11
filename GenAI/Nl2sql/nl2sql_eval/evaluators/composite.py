"""Configurable Composite Score aggregator with missing-dimension safeguards."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from nl2sql_eval.config import CRITICAL_COMPOSITE_COMPONENTS, DEFAULT_COMPOSITE_WEIGHTS


@dataclass
class CompositeScoreReport:
    """Weighted diagnostic composite score (never a standardized industry benchmark)."""

    composite_score: Optional[float]  # None when critical components are unavailable
    computable: bool
    components: Dict[str, Optional[float]]
    weights: Dict[str, float]
    missing_dimensions: List[str] = field(default_factory=list)
    critical_missing_dimensions: List[str] = field(default_factory=list)
    diagnostic_notice: str = (
        "Internal diagnostic metric only; not a standardized industry benchmark."
    )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_composite_score(
    execution_correctness: Optional[float],
    intent_alignment: Optional[float],
    schema_retrieval_quality: Optional[float],
    sql_structural_correctness: Optional[float],
    result_quality: Optional[float],
    sql_safety: Optional[float],
    weights: Optional[Dict[str, float]] = None,
) -> CompositeScoreReport:
    """Compute weighted composite score (0-100) only when critical dimensions are available."""
    w = dict(weights or DEFAULT_COMPOSITE_WEIGHTS)
    raw_components: Dict[str, Optional[float]] = {
        "execution_correctness": execution_correctness,
        "intent_alignment": intent_alignment,
        "schema_retrieval_quality": schema_retrieval_quality,
        "sql_structural_correctness": sql_structural_correctness,
        "result_quality": result_quality,
        "sql_safety": sql_safety,
    }

    normalized_components: Dict[str, Optional[float]] = {}
    missing: List[str] = []
    critical_missing: List[str] = []

    for key, val in raw_components.items():
        if val is None:
            normalized_components[key] = None
            missing.append(key)
            if key in CRITICAL_COMPOSITE_COMPONENTS:
                critical_missing.append(key)
        else:
            normalized_components[key] = round(max(0.0, min(100.0, float(val))), 2)

    if critical_missing or missing:
        # Do not compute a misleading composite score when any required/critical component is missing.
        if critical_missing:
            return CompositeScoreReport(
                composite_score=None,
                computable=False,
                components=normalized_components,
                weights=w,
                missing_dimensions=missing,
                critical_missing_dimensions=critical_missing,
            )

    # If non-critical dimensions are missing (e.g. ad-hoc SQL without schema retrieval),
    # do NOT fabricate them: mark missing_dimensions clearly AND guard when >1 missing or critical missing.
    if missing:
        return CompositeScoreReport(
            composite_score=None,
            computable=False,
            components=normalized_components,
            weights=w,
            missing_dimensions=missing,
            critical_missing_dimensions=critical_missing,
        )

    total = sum(
        float(normalized_components[k]) * float(w[k])
        for k in w.keys()
        if normalized_components.get(k) is not None
    )
    return CompositeScoreReport(
        composite_score=round(total, 2),
        computable=True,
        components=normalized_components,
        weights=w,
        missing_dimensions=[],
        critical_missing_dimensions=[],
    )
