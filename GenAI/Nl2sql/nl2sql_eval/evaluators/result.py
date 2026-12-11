"""Deterministic result set comparison evaluator."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple


@dataclass
class ResultComparison:
    """Detailed deterministic comparison between reference and generated query results."""

    execution_accuracy: bool
    result_correctness_score: float  # 0-100
    result_similarity: float  # 0-100
    column_match: bool
    column_count_match: bool
    expected_columns: List[str]
    generated_columns: List[str]
    expected_row_count: int
    generated_row_count: int
    matched_rows: int
    missing_rows: List[List[Any]] = field(default_factory=list)
    extra_rows: List[List[Any]] = field(default_factory=list)
    duplicate_rows: List[List[Any]] = field(default_factory=list)
    null_mismatches: int = 0
    order_relevant: bool = False
    order_matched: Optional[bool] = None
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def values_equal(
    a: Any,
    b: Any,
    abs_tol: float = 1e-4,
    rel_tol: float = 1e-4,
) -> Tuple[bool, bool]:
    """Compare two cell values deterministically.

    Returns (is_equal, is_null_mismatch).
    NULL == NULL is True; NULL != 0 and NULL != ''.
    """
    if a is None and b is None:
        return True, False
    if a is None or b is None:
        return False, True
    if _is_number(a) and _is_number(b):
        fa, fb = float(a), float(b)
        if math.isnan(fa) and math.isnan(fb):
            return True, False
        if math.isinf(fa) or math.isinf(fb):
            return fa == fb, False
        return math.isclose(fa, fb, rel_tol=rel_tol, abs_tol=abs_tol), False
    if isinstance(a, str) and isinstance(b, str):
        return a == b, False
    return str(a) == str(b), False


def rows_equal(
    row_a: Sequence[Any],
    row_b: Sequence[Any],
    abs_tol: float = 1e-4,
    rel_tol: float = 1e-4,
) -> Tuple[bool, int]:
    """Compare two rows element-wise with float tolerance and strict NULL semantics."""
    if len(row_a) != len(row_b):
        return False, 0
    null_mismatches = 0
    all_eq = True
    for va, vb in zip(row_a, row_b):
        eq, null_mm = values_equal(va, vb, abs_tol=abs_tol, rel_tol=rel_tol)
        if null_mm:
            null_mismatches += 1
        if not eq:
            all_eq = False
    return all_eq, null_mismatches


def _canonical_row_key(row: Sequence[Any], abs_tol: float) -> Tuple[Any, ...]:
    """Create a hashable key for approximate-float + exact-NULL grouping."""
    decimals = max(0, min(6, int(round(-math.log10(abs_tol))) - 1)) if abs_tol > 0 else 6
    key_parts: List[Any] = []
    for v in row:
        if v is None:
            key_parts.append(("NULL", None))
        elif _is_number(v):
            key_parts.append(("NUM", round(float(v), decimals)))
        else:
            key_parts.append(("STR", str(v)))
    return tuple(key_parts)


def compare_results(
    expected_columns: List[str],
    expected_rows: List[Sequence[Any]],
    generated_columns: List[str],
    generated_rows: List[Sequence[Any]],
    order_relevant: bool = False,
    abs_tol: float = 1e-4,
    rel_tol: float = 1e-4,
) -> ResultComparison:
    """Deterministically compare generated SQL result set against reference result set."""
    notes: List[str] = []
    exp_norm_cols = [c.strip().lower() for c in expected_columns]
    gen_norm_cols = [c.strip().lower() for c in generated_columns]
    col_count_match = len(expected_columns) == len(generated_columns)
    col_name_match = exp_norm_cols == gen_norm_cols

    if not col_count_match:
        notes.append(
            f"Column count mismatch: expected {len(expected_columns)}, got {len(generated_columns)}."
        )
        return ResultComparison(
            execution_accuracy=False,
            result_correctness_score=0.0,
            result_similarity=0.0,
            column_match=False,
            column_count_match=False,
            expected_columns=list(expected_columns),
            generated_columns=list(generated_columns),
            expected_row_count=len(expected_rows),
            generated_row_count=len(generated_rows),
            matched_rows=0,
            missing_rows=[list(r) for r in expected_rows],
            extra_rows=[list(r) for r in generated_rows],
            duplicate_rows=[],
            null_mismatches=0,
            order_relevant=order_relevant,
            order_matched=False if order_relevant else None,
            notes=notes,
        )

    if not col_name_match:
        notes.append(
            f"Column names differ (alias difference): expected {expected_columns}, got {generated_columns}."
        )

    # Edge case: both empty
    if len(expected_rows) == 0 and len(generated_rows) == 0:
        score = 100.0 if col_name_match else 95.0
        return ResultComparison(
            execution_accuracy=True,
            result_correctness_score=score,
            result_similarity=score,
            column_match=col_name_match,
            column_count_match=True,
            expected_columns=list(expected_columns),
            generated_columns=list(generated_columns),
            expected_row_count=0,
            generated_row_count=0,
            matched_rows=0,
            order_relevant=order_relevant,
            order_matched=True if order_relevant else None,
            notes=notes,
        )

    # Multiset matching with tolerance: greedily match each expected row to an unmatched generated row
    used_gen = [False] * len(generated_rows)
    matched_count = 0
    missing_rows: List[List[Any]] = []
    null_mismatches_total = 0

    for erow in expected_rows:
        found_idx = -1
        for g_idx, grow in enumerate(generated_rows):
            if used_gen[g_idx]:
                continue
            eq, _ = rows_equal(erow, grow, abs_tol=abs_tol, rel_tol=rel_tol)
            if eq:
                found_idx = g_idx
                break
        if found_idx >= 0:
            used_gen[found_idx] = True
            matched_count += 1
        else:
            missing_rows.append(list(erow))

    extra_rows: List[List[Any]] = [
        list(grow) for idx, grow in enumerate(generated_rows) if not used_gen[idx]
    ]

    # Detect duplicate rows in generated output relative to expected multiset
    exp_counts = Counter(_canonical_row_key(r, abs_tol) for r in expected_rows)
    gen_counts = Counter(_canonical_row_key(r, abs_tol) for r in generated_rows)
    duplicate_rows: List[List[Any]] = []
    seen_dup_keys = set()
    for grow in generated_rows:
        k = _canonical_row_key(grow, abs_tol)
        if gen_counts[k] > exp_counts[k] and gen_counts[k] > 1 and k not in seen_dup_keys:
            seen_dup_keys.add(k)
            duplicate_rows.append(list(grow))

    # Count NULL mismatches when row counts align or on unmatched rows
    for idx in range(min(len(expected_rows), len(generated_rows))):
        _, n_mm = rows_equal(expected_rows[idx], generated_rows[idx], abs_tol=abs_tol, rel_tol=rel_tol)
        null_mismatches_total += n_mm

    # Check sequence order when order is semantically relevant
    order_matched: Optional[bool] = None
    if order_relevant:
        if len(expected_rows) != len(generated_rows):
            order_matched = False
        else:
            order_matched = all(
                rows_equal(e, g, abs_tol=abs_tol, rel_tol=rel_tol)[0]
                for e, g in zip(expected_rows, generated_rows)
            )
            if not order_matched and not missing_rows and not extra_rows:
                notes.append("Row multiset matches, but ordering differs when order is semantically relevant.")

    if missing_rows:
        notes.append(f"{len(missing_rows)} expected row(s) missing.")
    if extra_rows:
        notes.append(f"{len(extra_rows)} extra row(s) returned.")
    if duplicate_rows:
        notes.append(f"{len(duplicate_rows)} unexpected duplicate row pattern(s) detected.")
    if null_mismatches_total > 0:
        notes.append(f"{null_mismatches_total} NULL vs non-NULL cell mismatch(es) observed.")

    # Compute Jaccard-style multiset similarity (0-100)
    union_size = matched_count + len(missing_rows) + len(extra_rows)
    multiset_sim = (matched_count / union_size * 100.0) if union_size > 0 else 100.0

    # Adjust for column alias mismatch (minor penalty) and ordering mismatch (meaningful penalty if order relevant)
    similarity = multiset_sim
    if order_relevant and order_matched is False:
        similarity *= 0.80
    if not col_name_match:
        similarity = max(0.0, similarity - 3.0)
    if duplicate_rows:
        similarity = max(0.0, similarity - min(15.0, 5.0 * len(duplicate_rows)))

    # Execution accuracy is strict: no missing rows, no extra rows, no duplicates, and order matches when relevant.
    exact_values_match = (len(missing_rows) == 0 and len(extra_rows) == 0 and len(duplicate_rows) == 0)
    exec_acc = exact_values_match and (True if not order_relevant else bool(order_matched))

    score = 100.0 if exec_acc and col_name_match else round(similarity, 2)
    if exec_acc and not col_name_match:
        # Semantically exact execution result even with different column alias
        score = 97.0

    return ResultComparison(
        execution_accuracy=exec_acc,
        result_correctness_score=round(score, 2),
        result_similarity=round(similarity, 2),
        column_match=col_name_match,
        column_count_match=col_count_match,
        expected_columns=list(expected_columns),
        generated_columns=list(generated_columns),
        expected_row_count=len(expected_rows),
        generated_row_count=len(generated_rows),
        matched_rows=matched_count,
        missing_rows=missing_rows,
        extra_rows=extra_rows,
        duplicate_rows=duplicate_rows,
        null_mismatches=null_mismatches_total,
        order_relevant=order_relevant,
        order_matched=order_matched,
        notes=notes,
    )
