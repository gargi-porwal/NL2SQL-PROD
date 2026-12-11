"""Configuration defaults for the NL2SQL Evaluation Engine."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NL2SQL_DATA_DIR") or (BASE_DIR / "data"))
SNAPSHOT_DB_PATH = DATA_DIR / "enterprise_snapshot.db"
EVAL_STORE_DB_PATH = DATA_DIR / "eval_history.db"


def load_dotenv(env_path: Path | None = None) -> None:
    """Load non-empty KEY=VALUE pairs from .env into os.environ without overriding existing vars."""
    target = env_path or (BASE_DIR / ".env")
    if not target.exists():
        return
    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and val and key not in os.environ:
            os.environ[key] = val


load_dotenv()

DEFAULT_INTENT_WEIGHTS: Dict[str, float] = {
    "metric_correctness": 0.15,
    "table_selection_correctness": 0.12,
    "column_selection_correctness": 0.10,
    "join_correctness": 0.13,
    "filter_correctness": 0.12,
    "date_range_correctness": 0.10,
    "aggregation_correctness": 0.10,
    "grouping_correctness": 0.08,
    "sorting_correctness": 0.05,
    "limit_correctness": 0.05,
}

DEFAULT_COMPOSITE_WEIGHTS: Dict[str, float] = {
    "execution_correctness": 0.35,
    "intent_alignment": 0.25,
    "schema_retrieval_quality": 0.15,
    "sql_structural_correctness": 0.10,
    "result_quality": 0.10,
    "sql_safety": 0.05,
}

CRITICAL_COMPOSITE_COMPONENTS = (
    "execution_correctness",
    "intent_alignment",
    "result_quality",
)


@dataclass
class EvalConfig:
    """Configurable parameters for an evaluation run."""

    float_abs_tol: float = 1e-4
    float_rel_tol: float = 1e-4
    retrieval_k: int = 5
    sql_timeout_seconds: float = 2.0
    intent_weights: Dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_INTENT_WEIGHTS)
    )
    composite_weights: Dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_COMPOSITE_WEIGHTS)
    )
    enable_test_suite: bool = True
    enable_llm_judge: bool = False
    judge_provider: str = "auto"  # "auto" | "gemini" | "deepseek"
    gemini_api_key: str | None = field(
        default_factory=lambda: os.environ.get("GEMINI_API_KEY") or None
    )
    gemini_judge_model: str = "gemini-2.5-flash"
    gemini_temperature: float = 0.0
    deepseek_api_key: str | None = field(
        default_factory=lambda: os.environ.get("DEEPSEEK_API_KEY") or None
    )
    deepseek_base_url: str = field(
        default_factory=lambda: os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com"
    )
    deepseek_model: str = field(
        default_factory=lambda: os.environ.get("DEEPSEEK_MODEL") or "deepseek-chat"
    )
    generator_model: str = "nl2sql-improved-v2"

    def validate(self) -> None:
        """Validate weight sums and positive tolerances."""
        if self.float_abs_tol < 0 or self.float_rel_tol < 0:
            raise ValueError("Float tolerances must be non-negative.")
        if self.retrieval_k < 1:
            raise ValueError("retrieval_k must be >= 1.")
        intent_sum = sum(self.intent_weights.values())
        if abs(intent_sum - 1.0) > 1e-3:
            raise ValueError(f"Intent weights must sum to 1.0 (got {intent_sum:.4f}).")
        comp_sum = sum(self.composite_weights.values())
        if abs(comp_sum - 1.0) > 1e-3:
            raise ValueError(
                f"Composite weights must sum to 1.0 (got {comp_sum:.4f})."
            )
