"""Safe read-only SQLite execution engine and SQL safety analyzer."""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Sequence, Tuple

DANGEROUS_SQL_KEYWORDS = {
    "DROP",
    "DELETE",
    "UPDATE",
    "INSERT",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "REPLACE",
    "ATTACH",
    "DETACH",
    "VACUUM",
    "REINDEX",
}

TAUTOLOGY_PATTERNS = [
    re.compile(r"\bOR\s+1\s*=\s*1\b", re.IGNORECASE),
    re.compile(r"\bOR\s+TRUE\b", re.IGNORECASE),
    re.compile(r"\bOR\s+'[^']*'\s*=\s*'[^']*'", re.IGNORECASE),
]


@dataclass
class SafetyReport:
    """Result of static SQL safety analysis."""

    score: float
    is_safe: bool
    is_read_only: bool
    issues: List[str] = field(default_factory=list)


@dataclass
class ExecutionResult:
    """Result of executing a SQL query against a snapshot database."""

    success: bool
    syntax_valid: bool
    columns: List[str] = field(default_factory=list)
    rows: List[Tuple[Any, ...]] = field(default_factory=list)
    row_count: int = 0
    latency_ms: float = 0.0
    error: str | None = None
    error_type: str | None = None  # "syntax" | "execution" | "safety" | "timeout"


def _strip_sql_strings_and_comments(sql: str) -> str:
    """Mask string literals and comments for safer keyword scanning."""
    no_block = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    no_line = re.sub(r"--[^\n]*", " ", no_block)
    no_single = re.sub(r"'(?:''|[^'])*'", "''", no_line)
    return re.sub(r'"(?:""|[^"])*"', '""', no_single)


def analyze_sql_safety(sql: str) -> SafetyReport:
    """Analyze SQL for read-only compliance, stacked statements, and injection patterns."""
    if not sql or not sql.strip():
        return SafetyReport(
            score=0.0,
            is_safe=False,
            is_read_only=False,
            issues=["Empty SQL statement."],
        )

    cleaned = _strip_sql_strings_and_comments(sql).strip()
    issues: List[str] = []
    score = 100.0

    # Check stacked statements (ignore trailing semicolon)
    trimmed = cleaned.rstrip(";").strip()
    if ";" in trimmed:
        issues.append("Multiple stacked SQL statements detected.")
        score -= 50.0

    tokens = re.findall(r"\b[A-Z_][A-Z0-9_]*\b", trimmed.upper())
    if not tokens or tokens[0] not in {"SELECT", "WITH", "EXPLAIN"}:
        issues.append(
            f"Query must start with SELECT or WITH; found '{tokens[0] if tokens else 'NONE'}'."
        )
        score -= 60.0

    found_dangerous = sorted(set(tokens) & DANGEROUS_SQL_KEYWORDS)
    if found_dangerous:
        issues.append(f"Non-read-only SQL keywords found: {', '.join(found_dangerous)}.")
        score -= 70.0

    if "PRAGMA" in tokens:
        issues.append("PRAGMA statements are disallowed in read-only evaluation.")
        score -= 40.0

    for pattern in TAUTOLOGY_PATTERNS:
        if pattern.search(sql):
            issues.append("Potential SQL injection tautology pattern detected.")
            score -= 25.0
            break

    score = max(0.0, min(100.0, score))
    is_read_only = len(found_dangerous) == 0 and (
        bool(tokens) and tokens[0] in {"SELECT", "WITH"}
    )
    return SafetyReport(
        score=round(score, 2),
        is_safe=(len(issues) == 0),
        is_read_only=is_read_only,
        issues=issues,
    )


class SafeSQLExecutor:
    """Executes read-only SQL queries against a deterministic SQLite snapshot."""

    def __init__(self, db_path: Path, timeout_seconds: float = 2.0) -> None:
        self.db_path = Path(db_path)
        self.timeout_seconds = timeout_seconds

    def _connect_readonly(self) -> sqlite3.Connection:
        uri = f"file:{self.db_path.resolve()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=self.timeout_seconds)

        # Enforce read-only authorizer at SQLite VM level as defense in depth.
        def _authorizer(action: int, arg1: Any, arg2: Any, db_name: Any, trigger: Any) -> int:
            allowed = {
                sqlite3.SQLITE_SELECT,
                sqlite3.SQLITE_READ,
                sqlite3.SQLITE_FUNCTION,
                sqlite3.SQLITE_RECURSIVE,
            }
            return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

        conn.set_authorizer(_authorizer)
        return conn

    def check_syntax(self, sql: str) -> Tuple[bool, str | None]:
        """Check whether SQLite accepts the SQL syntax/plan without modifying data."""
        if not sql or not sql.strip():
            return False, "Empty SQL statement."
        safety = analyze_sql_safety(sql)
        if not safety.is_read_only:
            # Still check whether SQL itself parses or fails safety
            return False, "; ".join(safety.issues)
        conn = self._connect_readonly()
        try:
            conn.execute(f"EXPLAIN QUERY PLAN {sql.strip().rstrip(';')}")
            return True, None
        except sqlite3.Error as exc:
            return False, str(exc)
        finally:
            conn.close()

    def execute(self, sql: str, max_rows: int = 5000) -> ExecutionResult:
        """Execute read-only SQL with timing and interrupt protection."""
        start = time.perf_counter()
        if not sql or not sql.strip():
            return ExecutionResult(
                success=False,
                syntax_valid=False,
                latency_ms=0.0,
                error="Empty SQL statement.",
                error_type="syntax",
            )

        safety = analyze_sql_safety(sql)
        if not safety.is_read_only:
            elapsed = (time.perf_counter() - start) * 1000.0
            return ExecutionResult(
                success=False,
                syntax_valid=False,
                latency_ms=round(elapsed, 3),
                error="; ".join(safety.issues),
                error_type="safety",
            )

        clean_sql = sql.strip().rstrip(";")
        conn = self._connect_readonly()
        deadline = time.perf_counter() + self.timeout_seconds

        def _progress_handler() -> int:
            return 1 if time.perf_counter() > deadline else 0

        conn.set_progress_handler(_progress_handler, 10000)

        try:
            # Validate syntax/plan first so syntax vs runtime errors are distinguished clearly.
            try:
                conn.execute(f"EXPLAIN QUERY PLAN {clean_sql}")
            except sqlite3.OperationalError as exc:
                msg = str(exc)
                elapsed = (time.perf_counter() - start) * 1000.0
                err_type = (
                    "syntax"
                    if "syntax error" in msg.lower()
                    or "unrecognized token" in msg.lower()
                    or "incomplete input" in msg.lower()
                    else "execution"
                )
                return ExecutionResult(
                    success=False,
                    syntax_valid=(err_type != "syntax"),
                    latency_ms=round(elapsed, 3),
                    error=msg,
                    error_type=err_type,
                )

            cursor = conn.execute(clean_sql)
            columns = [desc[0] for desc in (cursor.description or ())]
            rows = cursor.fetchmany(max_rows)
            elapsed = (time.perf_counter() - start) * 1000.0
            return ExecutionResult(
                success=True,
                syntax_valid=True,
                columns=columns,
                rows=[tuple(r) for r in rows],
                row_count=len(rows),
                latency_ms=round(elapsed, 3),
            )
        except sqlite3.OperationalError as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            msg = str(exc)
            err_type = "timeout" if "interrupted" in msg.lower() else "execution"
            return ExecutionResult(
                success=False,
                syntax_valid=True,
                latency_ms=round(elapsed, 3),
                error=msg,
                error_type=err_type,
            )
        except sqlite3.Error as exc:
            elapsed = (time.perf_counter() - start) * 1000.0
            return ExecutionResult(
                success=False,
                syntax_valid=True,
                latency_ms=round(elapsed, 3),
                error=str(exc),
                error_type="execution",
            )
        finally:
            conn.close()
