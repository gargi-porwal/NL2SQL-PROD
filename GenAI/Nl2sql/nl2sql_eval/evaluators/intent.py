"""Natural Language Intent Alignment Evaluator across 10 independent dimensions."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Set

from nl2sql_eval.config import DEFAULT_INTENT_WEIGHTS
from nl2sql_eval.dataset.golden_dataset import GoldenQuestion
from nl2sql_eval.sql_parser import ParsedSQL, parse_sql


@dataclass
class RequirementCheck:
    """Single item in the intent requirement checklist."""

    dimension: str
    requirement: str
    status: str  # "MET" | "MISSING" | "INCORRECT"
    detail: str


@dataclass
class IntentAlignmentReport:
    """Independent 0-100 dimension scores, weighted overall score, and missing/incorrect items."""

    overall_score: float
    dimension_scores: Dict[str, float]
    weights: Dict[str, float]
    missing_requirements: List[str] = field(default_factory=list)
    incorrect_requirements: List[str] = field(default_factory=list)
    checklist: List[RequirementCheck] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _norm_col_token(col: str) -> str:
    return col.strip().lower().split(".")[-1]


def _full_sql_lower(parsed: ParsedSQL) -> str:
    return parsed.raw_sql.lower()


def _check_filter_matched(flt: Dict[str, Any], parsed: ParsedSQL) -> tuple[bool, str]:
    """Check whether an expected filter condition appears semantically in parsed SQL."""
    col_full = str(flt.get("column", "")).lower()
    col_short = _norm_col_token(col_full)
    op = str(flt.get("operator", "")).upper()
    val = flt.get("value")
    kind = str(flt.get("kind", "value"))

    search_space = " ".join(
        [parsed.where_clause, parsed.having_clause]
        + [j.get("on", "") for j in parsed.joins]
        + [parsed.raw_sql]
    ).lower()

    if kind == "date_range" and isinstance(val, list) and len(val) == 2:
        start_d, end_d = str(val[0]).lower(), str(val[1]).lower()
        col_present = col_short in search_space or col_full in search_space
        if not col_present:
            return False, f"Date column '{col_full}' not referenced in filters."
        # Direct start & end match, BETWEEN, or strftime('%Y', col) = 'YYYY' for full year
        if start_d in search_space and end_d in search_space:
            return True, f"Date bounds {start_d}..{end_d} matched on {col_full}."
        if start_d.endswith("-01-01") and end_d.endswith("-12-31") and start_d[:4] == end_d[:4]:
            year = start_d[:4]
            if re.search(rf"strftime\s*\(\s*'%y'\s*,\s*[^)]*{re.escape(col_short)}[^)]*\)\s*=\s*'{year}'", search_space) or re.search(
                rf"{re.escape(col_short)}\s+like\s+'{year}-%'", search_space
            ):
                return True, f"Full-year date filter '{year}' matched on {col_full}."
        return False, f"Expected date range {start_d} to {end_d} on '{col_full}' not found or incorrect."

    if op in {"IS NULL", "IS NOT NULL"}:
        pat = rf"\b(?:[a-z_]+\.)?{re.escape(col_short)}\s+{re.escape(op.lower())}\b"
        if re.search(pat, search_space):
            return True, f"NULL filter '{col_short} {op}' matched."
        return False, f"Missing '{col_short} {op}' filter."

    if kind == "subquery":
        if op in {"NOT EXISTS", "NOT IN"}:
            has_sub = ("not exists" in search_space or "not in" in search_space or "left join" in search_space)
            return (has_sub, f"Subquery filter '{op}' present.") if has_sub else (False, f"Missing '{op}' subquery logic.")
        has_subq = parsed.has_subquery or parsed.has_cte or ("exists" in search_space)
        if not has_subq:
            return False, f"Missing subquery/CTE logic for filter on '{col_full}'."
        if isinstance(val, list):
            if all(str(v).lower() in search_space for v in val):
                return True, f"Subquery filter values {val} matched."
            return False, f"Subquery filter values {val} incomplete."
        return True, f"Subquery filter on '{col_full}' matched."

    if kind == "window_filter":
        has_win = parsed.has_window or ("offset 1" in search_space)
        if has_win and (str(val).lower() in search_space or "offset 1" in search_space):
            return True, f"Rank/window filter '{col_short} {op} {val}' matched."
        return False, f"Missing rank/window filter '{col_short} {op} {val}'."

    # Standard value filter
    if col_short not in search_space and col_full not in search_space:
        return False, f"Filter column '{col_full}' missing from SQL."
    if val is not None:
        if isinstance(val, list):
            missing_vals = [str(v) for v in val if str(v).lower() not in search_space]
            if missing_vals:
                return False, f"Filter on '{col_full}' missing value(s): {missing_vals}."
        else:
            val_str = str(val).lower()
            if val_str not in search_space:
                return False, f"Filter value '{val}' for '{col_full}' missing or incorrect."
    return True, f"Filter '{col_full} {op} {val}' matched."


def evaluate_intent_alignment(
    question: GoldenQuestion,
    generated_sql: str,
    weights: Optional[Dict[str, float]] = None,
) -> IntentAlignmentReport:
    """Score generated SQL across 10 NL intent dimensions and pinpoint missing/incorrect requirements."""
    w = dict(weights or DEFAULT_INTENT_WEIGHTS)
    parsed = parse_sql(generated_sql)

    missing_reqs: List[str] = []
    incorrect_reqs: List[str] = []
    checklist: List[RequirementCheck] = []

    if not parsed.normalized_sql:
        zero_scores = {k: 0.0 for k in w.keys()}
        missing_reqs.append("No valid SQL generated.")
        return IntentAlignmentReport(
            overall_score=0.0,
            dimension_scores=zero_scores,
            weights=w,
            missing_requirements=missing_reqs,
            incorrect_requirements=[],
            checklist=[
                RequirementCheck("sql", "Generate valid SQL query", "MISSING", "Generated SQL is empty.")
            ],
        )

    raw_low = _full_sql_lower(parsed)
    gen_tables = set(parsed.tables)
    req_tables = set(question.required_tables)

    # 1. Table selection correctness
    if req_tables:
        matched_tbls = req_tables & gen_tables
        miss_tbls = sorted(req_tables - gen_tables)
        extra_tbls = sorted(gen_tables - req_tables)
        recall = len(matched_tbls) / len(req_tables)
        precision = len(matched_tbls) / len(gen_tables) if gen_tables else 0.0
        tbl_score = (0.7 * recall + 0.3 * precision) * 100.0
        for t in miss_tbls:
            msg = f"Missing required table '{t}'."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("table_selection_correctness", f"Include table {t}", "MISSING", msg))
        for t in extra_tbls:
            msg = f"Unexpected extra table '{t}' referenced."
            incorrect_reqs.append(msg)
            checklist.append(RequirementCheck("table_selection_correctness", f"Avoid unrelated table {t}", "INCORRECT", msg))
        for t in sorted(matched_tbls):
            checklist.append(RequirementCheck("table_selection_correctness", f"Include table {t}", "MET", f"Table '{t}' selected."))
    else:
        tbl_score = 100.0

    # 2. Column selection correctness
    req_cols = set(question.required_columns)
    gen_cols = set(parsed.columns)
    if req_cols:
        matched_cols = req_cols & gen_cols
        # Also allow short-name match if unambiguous in SQL
        for rc in req_cols - matched_cols:
            if _norm_col_token(rc) in raw_low and rc.split(".")[0] in gen_tables:
                matched_cols.add(rc)
        miss_cols = sorted(req_cols - matched_cols)
        col_recall = len(matched_cols) / len(req_cols)
        extra_cols = gen_cols - req_cols
        col_prec = len(matched_cols) / max(len(gen_cols), 1)
        col_score = (0.75 * col_recall + 0.25 * min(1.0, col_prec + 0.2)) * 100.0
        if "select *" in raw_low:
            col_score = min(col_score, 65.0)
            incorrect_reqs.append("Used SELECT * instead of explicit required columns.")
        for c in miss_cols:
            msg = f"Missing required column '{c}'."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("column_selection_correctness", f"Reference column {c}", "MISSING", msg))
        for c in sorted(matched_cols):
            checklist.append(RequirementCheck("column_selection_correctness", f"Reference column {c}", "MET", f"Column '{c}' referenced."))
    else:
        col_score = 100.0

    # 3. Join correctness
    req_joins = question.required_joins
    if req_joins:
        gen_join_pairs = {
            tuple(sorted([j["left_table"], j["right_table"]])): j
            for j in parsed.joins
        }
        matched_j = 0
        for rj in req_joins:
            pair = tuple(sorted([rj["left_table"], rj["right_table"]]))
            expected_type = rj.get("join_type", "INNER").upper()
            gj = gen_join_pairs.get(pair)
            if gj is None:
                msg = f"Missing {expected_type} JOIN between '{rj['left_table']}' and '{rj['right_table']}'."
                missing_reqs.append(msg)
                checklist.append(RequirementCheck("join_correctness", f"Join {pair[0]} <-> {pair[1]}", "MISSING", msg))
            elif expected_type == "LEFT" and gj["join_type"] != "LEFT":
                matched_j += 0.5
                msg = f"Expected LEFT JOIN between '{pair[0]}' and '{pair[1]}', found {gj['join_type']} JOIN."
                incorrect_reqs.append(msg)
                checklist.append(RequirementCheck("join_correctness", f"Use LEFT JOIN {pair[0]} <-> {pair[1]}", "INCORRECT", msg))
            else:
                matched_j += 1.0
                checklist.append(RequirementCheck("join_correctness", f"Join {pair[0]} <-> {pair[1]}", "MET", f"{gj['join_type']} JOIN matched."))
        join_score = (matched_j / len(req_joins)) * 100.0
    else:
        if parsed.joins:
            join_score = 70.0
            msg = "Unexpected JOIN clause added when single-table query was expected."
            incorrect_reqs.append(msg)
            checklist.append(RequirementCheck("join_correctness", "Single-table query without unnecessary joins", "INCORRECT", msg))
        else:
            join_score = 100.0

    # 4. Metric correctness
    exp_metrics = question.expected_metrics
    if exp_metrics:
        matched_m = 0.0
        for em in exp_metrics:
            agg = (em.get("aggregation") or "").upper()
            expr_low = em.get("expression", "").lower()
            # Extract column identifiers inside metric expression
            expr_cols = [
                t for t in re.findall(r"\b[a-z_]+\b", expr_low)
                if t not in {"sum", "avg", "count", "min", "max", "round", "coalesce", "distinct", "case", "when", "then", "else", "end", "as", "over", "partition", "by", "order", "desc", "asc", "julianday", "strftime", "dense_rank", "rank", "row_number"}
                and len(t) > 2
            ]
            has_agg = (not agg) or (agg in parsed.aggregations) or (agg == "WINDOW" and parsed.has_window)
            cols_hit = sum(1 for c in expr_cols if c in raw_low) / max(len(expr_cols), 1) if expr_cols else 1.0
            if has_agg and cols_hit >= 0.5:
                matched_m += 1.0 if cols_hit >= 0.99 else 0.7
                checklist.append(RequirementCheck("metric_correctness", f"Metric {em.get('alias') or em.get('expression')}", "MET", "Metric expression and aggregation matched."))
            elif has_agg:
                matched_m += 0.35
                msg = f"Metric '{em.get('alias') or em.get('expression')}' uses wrong column/formula."
                incorrect_reqs.append(msg)
                checklist.append(RequirementCheck("metric_correctness", f"Metric {em.get('alias') or em.get('expression')}", "INCORRECT", msg))
            else:
                msg = f"Missing expected metric '{em.get('expression')}' ({agg})."
                missing_reqs.append(msg)
                checklist.append(RequirementCheck("metric_correctness", f"Metric {em.get('alias') or em.get('expression')}", "MISSING", msg))
        metric_score = (matched_m / len(exp_metrics)) * 100.0
    else:
        if parsed.aggregations:
            metric_score = 65.0
            msg = f"Unexpected aggregation metrics {parsed.aggregations} when row-level listing was expected."
            incorrect_reqs.append(msg)
        else:
            metric_score = 100.0

    # 5 & 6. Filter correctness & Date-range correctness
    date_filters = [f for f in question.expected_filters if f.get("kind") == "date_range"]
    non_date_filters = [f for f in question.expected_filters if f.get("kind") != "date_range"]

    if non_date_filters:
        passed_f = 0
        for flt in non_date_filters:
            ok, detail = _check_filter_matched(flt, parsed)
            if ok:
                passed_f += 1
                checklist.append(RequirementCheck("filter_correctness", f"Filter {flt['column']} {flt['operator']} {flt.get('value')}", "MET", detail))
            else:
                if _norm_col_token(flt["column"]) in raw_low:
                    incorrect_reqs.append(detail)
                    checklist.append(RequirementCheck("filter_correctness", f"Filter {flt['column']} {flt['operator']} {flt.get('value')}", "INCORRECT", detail))
                else:
                    missing_reqs.append(detail)
                    checklist.append(RequirementCheck("filter_correctness", f"Filter {flt['column']} {flt['operator']} {flt.get('value')}", "MISSING", detail))
        filter_score = (passed_f / len(non_date_filters)) * 100.0
    else:
        if parsed.where_predicates and not date_filters:
            filter_score = 60.0
            msg = f"Unexpected WHERE filter(s) {parsed.where_predicates} not requested by question."
            incorrect_reqs.append(msg)
            checklist.append(RequirementCheck("filter_correctness", "No unexpected WHERE filters", "INCORRECT", msg))
        else:
            filter_score = 100.0

    if date_filters:
        passed_df = 0
        for dflt in date_filters:
            ok, detail = _check_filter_matched(dflt, parsed)
            if ok:
                passed_df += 1
                checklist.append(RequirementCheck("date_range_correctness", f"Date range {dflt['column']} {dflt['value']}", "MET", detail))
            else:
                if _norm_col_token(dflt["column"]) in raw_low:
                    incorrect_reqs.append(detail)
                    checklist.append(RequirementCheck("date_range_correctness", f"Date range {dflt['column']} {dflt['value']}", "INCORRECT", detail))
                else:
                    missing_reqs.append(detail)
                    checklist.append(RequirementCheck("date_range_correctness", f"Date range {dflt['column']} {dflt['value']}", "MISSING", detail))
        date_score = (passed_df / len(date_filters)) * 100.0
    else:
        date_score = 100.0

    # 7. Aggregation correctness
    expected_aggs = {
        str(m.get("aggregation")).upper()
        for m in exp_metrics
        if m.get("aggregation") and str(m.get("aggregation")).upper() != "WINDOW"
    }
    gen_aggs = set(parsed.aggregations)
    if expected_aggs:
        matched_a = expected_aggs & gen_aggs
        miss_a = sorted(expected_aggs - gen_aggs)
        extra_a = sorted(gen_aggs - expected_aggs)
        agg_score = (len(matched_a) / len(expected_aggs)) * 100.0
        if extra_a:
            agg_score = max(0.0, agg_score - 15.0 * len(extra_a))
        for a in miss_a:
            msg = f"Missing required aggregation function {a}()."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("aggregation_correctness", f"Use {a}() aggregation", "MISSING", msg))
        for a in sorted(matched_a):
            checklist.append(RequirementCheck("aggregation_correctness", f"Use {a}() aggregation", "MET", f"{a}() aggregation present."))
    else:
        if gen_aggs:
            agg_score = 50.0
            msg = f"Unexpected aggregation(s) {sorted(gen_aggs)} used."
            incorrect_reqs.append(msg)
        else:
            agg_score = 100.0

    # 8. Grouping correctness
    exp_grp = [_norm_col_token(g) for g in question.expected_group_by]
    gen_grp = [_norm_col_token(g) for g in parsed.group_by]
    if exp_grp:
        if not gen_grp:
            grp_score = 0.0
            msg = f"Missing GROUP BY on {question.expected_group_by}."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("grouping_correctness", f"GROUP BY {', '.join(question.expected_group_by)}", "MISSING", msg))
        else:
            exp_set, gen_set = set(exp_grp), set(gen_grp)
            # Check alias equivalence for expressions like order_month / ticket_year / parent_category
            matched_g = 0
            for eg in exp_set:
                if eg in gen_set or any(eg in g_item or g_item in eg for g_item in gen_set) or (
                    eg in parsed.select_aliases and parsed.select_aliases[eg] in " ".join(parsed.group_by)
                ):
                    matched_g += 1
            grp_score = (matched_g / len(exp_set)) * 100.0
            if len(gen_set) > len(exp_set):
                grp_score = max(0.0, grp_score - 15.0)
            if grp_score == 100.0:
                checklist.append(RequirementCheck("grouping_correctness", f"GROUP BY {', '.join(question.expected_group_by)}", "MET", "GROUP BY matches expected grain."))
            else:
                msg = f"Incorrect GROUP BY grain: expected {question.expected_group_by}, got {parsed.group_by}."
                incorrect_reqs.append(msg)
                checklist.append(RequirementCheck("grouping_correctness", f"GROUP BY {', '.join(question.expected_group_by)}", "INCORRECT", msg))
    else:
        if gen_grp:
            grp_score = 40.0
            msg = f"Unexpected GROUP BY {parsed.group_by} when ungrouped result was expected."
            incorrect_reqs.append(msg)
        else:
            grp_score = 100.0

    # 9. Sorting correctness
    exp_ord = question.expected_order_by
    if exp_ord:
        if not parsed.order_by:
            sort_score = 0.0
            msg = f"Missing ORDER BY {exp_ord}."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("sorting_correctness", f"ORDER BY {exp_ord[0]['column']} {exp_ord[0]['direction']}", "MISSING", msg))
        else:
            matched_ord = 0.0
            for idx, eo in enumerate(exp_ord):
                if idx >= len(parsed.order_by):
                    break
                go = parsed.order_by[idx]
                eo_col = _norm_col_token(eo["column"])
                go_col = _norm_col_token(go["column"])
                # Resolve alias if go_col is an alias for an expression or vice versa
                col_ok = (eo_col == go_col) or (eo_col in parsed.select_aliases) or (go_col in parsed.select_aliases)
                dir_ok = eo["direction"].upper() == go["direction"].upper()
                if col_ok and dir_ok:
                    matched_ord += 1.0
                elif col_ok:
                    matched_ord += 0.4
                    msg = f"Wrong sort direction on '{eo['column']}': expected {eo['direction']}, got {go['direction']}."
                    incorrect_reqs.append(msg)
                else:
                    msg = f"Wrong ORDER BY column: expected '{eo['column']}', got '{go['column']}'."
                    incorrect_reqs.append(msg)
            sort_score = (matched_ord / len(exp_ord)) * 100.0
            if sort_score == 100.0:
                checklist.append(RequirementCheck("sorting_correctness", "ORDER BY specification", "MET", "Sorting column and direction matched."))
            else:
                checklist.append(RequirementCheck("sorting_correctness", "ORDER BY specification", "INCORRECT", f"Expected {exp_ord}, got {parsed.order_by}."))
    else:
        sort_score = 100.0

    # 10. Limit correctness
    if question.expected_limit is not None:
        if parsed.limit is None:
            limit_score = 0.0
            msg = f"Missing LIMIT {question.expected_limit}."
            missing_reqs.append(msg)
            checklist.append(RequirementCheck("limit_correctness", f"LIMIT {question.expected_limit}", "MISSING", msg))
        elif parsed.limit != question.expected_limit:
            limit_score = 25.0
            msg = f"Incorrect LIMIT: expected {question.expected_limit}, got {parsed.limit}."
            incorrect_reqs.append(msg)
            checklist.append(RequirementCheck("limit_correctness", f"LIMIT {question.expected_limit}", "INCORRECT", msg))
        else:
            limit_score = 100.0
            checklist.append(RequirementCheck("limit_correctness", f"LIMIT {question.expected_limit}", "MET", f"LIMIT {parsed.limit} matched."))
    else:
        if parsed.limit is not None:
            limit_score = 50.0
            msg = f"Unexpected LIMIT {parsed.limit} added when full result set was requested."
            incorrect_reqs.append(msg)
            checklist.append(RequirementCheck("limit_correctness", "No LIMIT restriction", "INCORRECT", msg))
        else:
            limit_score = 100.0

    dimension_scores = {
        "metric_correctness": round(metric_score, 2),
        "table_selection_correctness": round(tbl_score, 2),
        "column_selection_correctness": round(col_score, 2),
        "join_correctness": round(join_score, 2),
        "filter_correctness": round(filter_score, 2),
        "date_range_correctness": round(date_score, 2),
        "aggregation_correctness": round(agg_score, 2),
        "grouping_correctness": round(grp_score, 2),
        "sorting_correctness": round(sort_score, 2),
        "limit_correctness": round(limit_score, 2),
    }

    overall = sum(dimension_scores[dim] * weight for dim, weight in w.items())
    return IntentAlignmentReport(
        overall_score=round(overall, 2),
        dimension_scores=dimension_scores,
        weights=w,
        missing_requirements=missing_reqs,
        incorrect_requirements=incorrect_reqs,
        checklist=checklist,
    )
