"""SQLite persistence store for evaluation runs, per-case scores, and ad-hoc NL2SQL executions."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from nl2sql_eval.config import EVAL_STORE_DB_PATH

STORE_DDL = """
CREATE TABLE IF NOT EXISTS evaluation_runs (
    run_id TEXT PRIMARY KEY,
    run_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model_name TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    config_json TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NULL,
    question_id TEXT NULL,
    natural_language_question TEXT NOT NULL,
    difficulty_level TEXT NULL,
    evaluation_category TEXT NULL,
    generated_sql TEXT NOT NULL,
    reference_sql TEXT NULL,
    execution_accuracy INTEGER NULL,
    exact_match INTEGER NULL,
    syntax_valid INTEGER NOT NULL,
    intent_score REAL NULL,
    result_score REAL NULL,
    structural_similarity REAL NULL,
    retrieval_quality REAL NULL,
    composite_score REAL NULL,
    llm_judge_score REAL NULL,
    latency_ms REAL NOT NULL,
    primary_failure_category TEXT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (run_id) REFERENCES evaluation_runs(run_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_case_run_id ON case_evaluations(run_id);
CREATE INDEX IF NOT EXISTS idx_case_question_id ON case_evaluations(question_id);
"""


class EvaluationStore:
    """Persists evaluation runs, case-level results, configurations, and failure diagnostics."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or EVAL_STORE_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(STORE_DDL)
            conn.commit()
        finally:
            conn.close()

    def save_run(
        self,
        run_id: str,
        run_name: str,
        model_name: str,
        prompt_version: str,
        config: Dict[str, Any],
        summary: Dict[str, Any],
        cases: List[Dict[str, Any]],
        status: str = "completed",
    ) -> str:
        """Persist a full evaluation run and all its per-question evaluation records."""
        now = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            conn.execute(
                """INSERT OR REPLACE INTO evaluation_runs
                (run_id, run_name, created_at, model_name, prompt_version, config_json, summary_json, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id,
                    run_name,
                    now,
                    model_name,
                    prompt_version,
                    json.dumps(config),
                    json.dumps(summary),
                    status,
                ),
            )
            conn.execute("DELETE FROM case_evaluations WHERE run_id = ?", (run_id,))
            for case in cases:
                self._insert_case(conn, case, run_id=run_id, created_at=now)
            conn.commit()
        finally:
            conn.close()
        return run_id

    def save_single_case(self, case: Dict[str, Any], run_id: Optional[str] = None) -> int:
        """Persist a single NL2SQL execution + evaluation record."""
        now = datetime.now(timezone.utc).isoformat()
        conn = self._connect()
        try:
            row_id = self._insert_case(conn, case, run_id=run_id, created_at=now)
            conn.commit()
            return row_id
        finally:
            conn.close()

    def _insert_case(
        self,
        conn: sqlite3.Connection,
        case: Dict[str, Any],
        run_id: Optional[str],
        created_at: str,
    ) -> int:
        corr = case.get("correctness") or {}
        intent = case.get("intent") or {}
        res_cmp = corr.get("result_comparison") or {}
        ret = case.get("retrieval") or {}
        comp = case.get("composite") or {}
        judge = case.get("llm_judge") or {}
        fail = case.get("failure_classification") or {}

        cur = conn.execute(
            """INSERT INTO case_evaluations (
                run_id, question_id, natural_language_question, difficulty_level,
                evaluation_category, generated_sql, reference_sql,
                execution_accuracy, exact_match, syntax_valid,
                intent_score, result_score, structural_similarity,
                retrieval_quality, composite_score, llm_judge_score,
                latency_ms, primary_failure_category, details_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_id,
                case.get("question_id"),
                case.get("natural_language_question", ""),
                case.get("difficulty_level"),
                case.get("evaluation_category"),
                case.get("generated_sql", ""),
                case.get("reference_sql"),
                1 if corr.get("execution_accuracy") else (0 if "execution_accuracy" in corr else None),
                1 if corr.get("normalized_exact_match") else (0 if "normalized_exact_match" in corr else None),
                1 if corr.get("syntax_valid", False) else 0,
                intent.get("overall_score"),
                res_cmp.get("result_correctness_score") if res_cmp else (0.0 if corr and not corr.get("execution_succeeded") else None),
                corr.get("structural_similarity"),
                ret.get("schema_retrieval_quality"),
                comp.get("composite_score"),
                judge.get("score"),
                float(corr.get("generated_latency_ms") or case.get("latency_ms") or 0.0),
                fail.get("primary_category"),
                json.dumps(case),
                created_at,
            ),
        )
        return int(cur.lastrowid)

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """List historical evaluation runs ordered newest-first."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT run_id, run_name, created_at, model_name, prompt_version,
                          config_json, summary_json, status
                   FROM evaluation_runs
                   ORDER BY created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "run_id": r["run_id"],
                        "run_name": r["run_name"],
                        "created_at": r["created_at"],
                        "model_name": r["model_name"],
                        "prompt_version": r["prompt_version"],
                        "config": json.loads(r["config_json"]),
                        "summary": json.loads(r["summary_json"]),
                        "status": r["status"],
                    }
                )
            return out
        finally:
            conn.close()

    def get_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve a specific evaluation run along with all its per-question cases."""
        conn = self._connect()
        try:
            r = conn.execute(
                "SELECT * FROM evaluation_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if not r:
                return None
            case_rows = conn.execute(
                "SELECT details_json FROM case_evaluations WHERE run_id = ? ORDER BY id ASC",
                (run_id,),
            ).fetchall()
            return {
                "run_id": r["run_id"],
                "run_name": r["run_name"],
                "created_at": r["created_at"],
                "model_name": r["model_name"],
                "prompt_version": r["prompt_version"],
                "config": json.loads(r["config_json"]),
                "summary": json.loads(r["summary_json"]),
                "status": r["status"],
                "cases": [json.loads(cr["details_json"]) for cr in case_rows],
            }
        finally:
            conn.close()

    def list_recent_executions(self, limit: int = 50) -> List[Dict[str, Any]]:
        """List recent standalone/integrated NL2SQL execution evaluations."""
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT id, run_id, question_id, natural_language_question,
                          execution_accuracy, composite_score, primary_failure_category,
                          latency_ms, created_at, details_json
                   FROM case_evaluations
                   ORDER BY id DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "run_id": r["run_id"],
                    "question_id": r["question_id"],
                    "natural_language_question": r["natural_language_question"],
                    "execution_accuracy": None if r["execution_accuracy"] is None else bool(r["execution_accuracy"]),
                    "composite_score": r["composite_score"],
                    "primary_failure_category": r["primary_failure_category"],
                    "latency_ms": r["latency_ms"],
                    "created_at": r["created_at"],
                    "details": json.loads(r["details_json"]),
                }
                for r in rows
            ]
        finally:
            conn.close()
