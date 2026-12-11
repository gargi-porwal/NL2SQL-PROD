"""Pure-Python SQL tokenizer, canonical normalizer, and structural clause extractor."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from nl2sql_eval.db.schema import SCHEMA_METADATA

SQL_KEYWORDS = {
    "SELECT", "FROM", "WHERE", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "OUTER",
    "CROSS", "ON", "GROUP", "BY", "HAVING", "ORDER", "ASC", "DESC", "LIMIT",
    "OFFSET", "AS", "AND", "OR", "NOT", "IN", "EXISTS", "BETWEEN", "LIKE",
    "IS", "NULL", "CASE", "WHEN", "THEN", "ELSE", "END", "WITH", "UNION",
    "ALL", "INTERSECT", "EXCEPT", "DISTINCT", "OVER", "PARTITION", "COUNT",
    "SUM", "AVG", "MIN", "MAX", "COALESCE", "IFNULL", "NULLIF", "ROUND",
    "STRFTIME", "JULIANDAY", "ABS", "CAST", "ROW_NUMBER", "RANK", "DENSE_RANK",
    "TRUE", "FALSE",
}

AGG_FUNCTIONS = {"COUNT", "SUM", "AVG", "MIN", "MAX"}
WINDOW_FUNCTIONS = {"ROW_NUMBER", "RANK", "DENSE_RANK", "LAG", "LEAD", "NTILE"}
KNOWN_TABLES = set(SCHEMA_METADATA.keys())
COLUMN_TO_TABLES: Dict[str, List[str]] = {}
for _tbl, _meta in SCHEMA_METADATA.items():
    for _col in _meta["columns"].keys():
        COLUMN_TO_TABLES.setdefault(_col, []).append(_tbl)


@dataclass
class Token:
    kind: str  # WORD | STRING | NUMBER | OP | PUNCT
    value: str


@dataclass
class ParsedSQL:
    """Structured SQL AST-like summary for structural and intent evaluation."""

    raw_sql: str
    normalized_sql: str
    tables: List[str] = field(default_factory=list)
    aliases: Dict[str, str] = field(default_factory=dict)
    cte_names: Set[str] = field(default_factory=set)
    columns: List[str] = field(default_factory=list)
    select_items: List[str] = field(default_factory=list)
    select_aliases: Dict[str, str] = field(default_factory=dict)
    joins: List[Dict[str, str]] = field(default_factory=list)
    where_clause: str = ""
    where_predicates: List[str] = field(default_factory=list)
    having_clause: str = ""
    having_predicates: List[str] = field(default_factory=list)
    aggregations: List[str] = field(default_factory=list)
    window_functions: List[str] = field(default_factory=list)
    group_by: List[str] = field(default_factory=list)
    order_by: List[Dict[str, str]] = field(default_factory=list)
    limit: Optional[int] = None
    has_subquery: bool = False
    has_window: bool = False
    has_cte: bool = False
    has_distinct: bool = False
    has_null_handling: bool = False
    has_set_op: bool = False


def strip_comments(sql: str) -> str:
    """Remove block and line SQL comments outside string literals."""
    out: List[str] = []
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            while i < n:
                out.append(sql[i])
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 1
                        out.append(sql[i])
                    else:
                        i += 1
                        break
                i += 1
        elif ch == "-" and i + 1 < n and sql[i + 1] == "-":
            i += 2
            while i < n and sql[i] != "\n":
                i += 1
            out.append(" ")
        elif ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i += 2
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def tokenize_sql(sql: str) -> List[Token]:
    """Tokenize SQL into words, strings, numbers, operators, and punctuation."""
    cleaned = strip_comments(sql)
    tokens: List[Token] = []
    i = 0
    n = len(cleaned)
    while i < n:
        ch = cleaned[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "'":
            start = i
            i += 1
            while i < n:
                if cleaned[i] == "'":
                    if i + 1 < n and cleaned[i + 1] == "'":
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            tokens.append(Token("STRING", cleaned[start:i]))
            continue
        if ch == '"':
            start = i
            i += 1
            while i < n and cleaned[i] != '"':
                i += 1
            i += 1
            ident = cleaned[start + 1 : i - 1]
            tokens.append(Token("WORD", ident))
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and cleaned[i + 1].isdigit()):
            start = i
            i += 1
            while i < n and (cleaned[i].isdigit() or cleaned[i] == "."):
                i += 1
            tokens.append(Token("NUMBER", cleaned[start:i]))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            i += 1
            while i < n and (cleaned[i].isalnum() or cleaned[i] == "_"):
                i += 1
            tokens.append(Token("WORD", cleaned[start:i]))
            continue
        if i + 1 < n and cleaned[i : i + 2] in {"<=", ">=", "<>", "!=", "||"}:
            op = cleaned[i : i + 2]
            if op == "<>":
                op = "!="
            tokens.append(Token("OP", op))
            i += 2
            continue
        if ch in {"=", "<", ">", "+", "-", "*", "/"}:
            tokens.append(Token("OP", ch))
            i += 1
            continue
        if ch in {"(", ")", ",", ".", ";"}:
            tokens.append(Token("PUNCT", ch))
            i += 1
            continue
        tokens.append(Token("PUNCT", ch))
        i += 1
    return tokens


def normalize_sql(sql: str) -> str:
    """Canonicalize SQL into a normalized string representation."""
    tokens = tokenize_sql(sql)
    while tokens and tokens[-1].value == ";":
        tokens.pop()
    if not tokens:
        return ""

    # Normalize INNER JOIN -> JOIN and OUTER keyword noise
    norm_tokens: List[Token] = []
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        up = tok.value.upper() if tok.kind == "WORD" else tok.value
        if (
            tok.kind == "WORD"
            and up == "INNER"
            and idx + 1 < len(tokens)
            and tokens[idx + 1].value.upper() == "JOIN"
        ):
            idx += 1
            continue
        if tok.kind == "WORD":
            if up in SQL_KEYWORDS:
                norm_tokens.append(Token("WORD", up))
            else:
                norm_tokens.append(Token("WORD", tok.value.lower()))
        else:
            norm_tokens.append(tok)
        idx += 1

    parts: List[str] = []
    for i, tok in enumerate(norm_tokens):
        prev = norm_tokens[i - 1] if i > 0 else None
        if prev is None:
            parts.append(tok.value)
            continue
        if tok.value in {".", ",", ")", ";"}:
            parts.append(tok.value)
        elif prev.value in {".", "("}:
            parts.append(tok.value)
        elif tok.value == "(" and prev.kind == "WORD" and prev.value.upper() in (
            AGG_FUNCTIONS | WINDOW_FUNCTIONS | {"COALESCE", "IFNULL", "NULLIF", "ROUND", "STRFTIME", "JULIANDAY", "ABS", "CAST"}
        ):
            parts.append(tok.value)
        else:
            parts.append(" " + tok.value)
    return "".join(parts).strip()


def _split_top_level(text: str, delimiter: str = ",") -> List[str]:
    """Split text by delimiter outside parentheses and single quotes."""
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_quote = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'":
            in_quote = not in_quote
            buf.append(ch)
        elif not in_quote:
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif depth == 0 and text[i : i + len(delimiter)] == delimiter:
                part = "".join(buf).strip()
                if part:
                    parts.append(part)
                buf = []
                i += len(delimiter)
                continue
            else:
                buf.append(ch)
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_top_level_and(text: str) -> List[str]:
    """Split a WHERE/HAVING expression by top-level AND (preserving BETWEEN ... AND ...)."""
    # Protect BETWEEN a AND b by temporarily replacing BETWEEN ... AND
    protected = re.sub(
        r"\bBETWEEN\s+([^\s]+)\s+AND\s+([^\s]+)",
        r"BETWEEN \1 __BETWEEN_AND__ \2",
        text,
        flags=re.IGNORECASE,
    )
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    in_quote = False
    i = 0
    n = len(protected)
    while i < n:
        ch = protected[i]
        if ch == "'":
            in_quote = not in_quote
            buf.append(ch)
            i += 1
            continue
        if not in_quote:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0 and re.match(r"\bAND\b", protected[i:], flags=re.IGNORECASE):
                prev_ok = i == 0 or not (protected[i - 1].isalnum() or protected[i - 1] == "_")
                if prev_ok:
                    part = "".join(buf).strip().replace("__BETWEEN_AND__", "AND")
                    if part:
                        parts.append(part)
                    buf = []
                    i += 3
                    continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip().replace("__BETWEEN_AND__", "AND")
    if tail:
        parts.append(tail)
    return parts


def _find_top_level_clauses(sql: str) -> Dict[str, str]:
    """Locate top-level SELECT/FROM/WHERE/GROUP BY/HAVING/ORDER BY/LIMIT slices of main query."""
    # Extract main query portion after WITH ... if present
    cleaned = strip_comments(sql).strip().rstrip(";")
    cte_names: Set[str] = set()

    main_sql = cleaned
    if re.match(r"^\s*WITH\b", cleaned, flags=re.IGNORECASE):
        # Walk past CTE blocks: WITH name AS (...), name2 AS (...) SELECT ...
        pos = re.match(r"^\s*WITH\s+(?:RECURSIVE\s+)?", cleaned, flags=re.IGNORECASE).end()
        while pos < len(cleaned):
            m_name = re.match(r"\s*([a-zA-Z_][a-zA-Z0-9_]*)\s+AS\s*\(", cleaned[pos:], flags=re.IGNORECASE)
            if not m_name:
                break
            cte_names.add(m_name.group(1).lower())
            pos += m_name.end() - 1  # at '('
            depth = 0
            in_q = False
            while pos < len(cleaned):
                c = cleaned[pos]
                if c == "'":
                    in_q = not in_q
                elif not in_q:
                    if c == "(":
                        depth += 1
                    elif c == ")":
                        depth -= 1
                        if depth == 0:
                            pos += 1
                            break
                pos += 1
            # skip comma if another CTE follows
            m_comma = re.match(r"\s*,\s*", cleaned[pos:])
            if m_comma:
                pos += m_comma.end()
            else:
                break
        main_sql = cleaned[pos:].strip()

    clause_patterns = [
        ("SELECT", r"\bSELECT\b"),
        ("FROM", r"\bFROM\b"),
        ("WHERE", r"\bWHERE\b"),
        ("GROUP_BY", r"\bGROUP\s+BY\b"),
        ("HAVING", r"\bHAVING\b"),
        ("ORDER_BY", r"\bORDER\s+BY\b"),
        ("LIMIT", r"\bLIMIT\b"),
    ]

    found: List[Tuple[int, int, str]] = []
    depth = 0
    in_q = False
    i = 0
    n = len(main_sql)
    while i < n:
        ch = main_sql[i]
        if ch == "'":
            in_q = not in_q
            i += 1
            continue
        if not in_q:
            if ch == "(":
                depth += 1
                i += 1
                continue
            if ch == ")":
                depth = max(0, depth - 1)
                i += 1
                continue
            if depth == 0:
                prev_ok = i == 0 or not (main_sql[i - 1].isalnum() or main_sql[i - 1] == "_")
                if prev_ok:
                    matched = False
                    for cname, pat in clause_patterns:
                        m = re.match(pat, main_sql[i:], flags=re.IGNORECASE)
                        if m:
                            found.append((i, i + m.end(), cname))
                            i += m.end()
                            matched = True
                            break
                    if matched:
                        continue
        i += 1

    slices: Dict[str, str] = {"__MAIN__": main_sql, "__CTES__": ",".join(sorted(cte_names))}
    for idx, (start, end, cname) in enumerate(found):
        next_start = found[idx + 1][0] if idx + 1 < len(found) else len(main_sql)
        slices[cname] = main_sql[end:next_start].strip()
    return slices


def parse_sql(sql: str) -> ParsedSQL:
    """Parse SQL into a structured ParsedSQL representation."""
    norm = normalize_sql(sql)
    if not norm:
        return ParsedSQL(raw_sql=sql, normalized_sql="")

    slices = _find_top_level_clauses(sql)
    cte_names = {c for c in slices.get("__CTES__", "").split(",") if c}
    has_cte = bool(cte_names) or bool(re.match(r"^\s*WITH\b", sql, flags=re.IGNORECASE))

    # Extract all real schema tables and aliases across entire SQL (including CTEs/subqueries)
    aliases: Dict[str, str] = {}
    tables_ordered: List[str] = []

    def _add_table(tbl: str, alias: Optional[str] = None) -> None:
        t_low = tbl.lower()
        if t_low in KNOWN_TABLES and t_low not in tables_ordered:
            tables_ordered.append(t_low)
        if alias:
            a_low = alias.lower()
            if a_low not in SQL_KEYWORDS and t_low in KNOWN_TABLES:
                aliases[a_low] = t_low

    table_ref_pat = re.compile(
        r"\b(?:FROM|JOIN)\s+([a-zA-Z_][a-zA-Z0-9_]*)(?:\s+(?:AS\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?",
        flags=re.IGNORECASE,
    )
    cleaned_no_strings = re.sub(r"'(?:''|[^'])*'", "''", strip_comments(sql))
    for m in table_ref_pat.finditer(cleaned_no_strings):
        tbl_name = m.group(1)
        maybe_alias = m.group(2)
        if maybe_alias and maybe_alias.upper() in SQL_KEYWORDS:
            maybe_alias = None
        _add_table(tbl_name, maybe_alias)

    # Parse joins across SQL
    joins: List[Dict[str, str]] = []
    join_pat = re.compile(
        r"\b(LEFT\s+OUTER|LEFT|RIGHT\s+OUTER|RIGHT|FULL\s+OUTER|FULL|CROSS|INNER)?\s*JOIN\s+"
        r"([a-zA-Z_][a-zA-Z0-9_]*)(?:\s+(?:AS\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?\s+"
        r"ON\s+([^\n]+?)(?=\b(?:LEFT|RIGHT|FULL|CROSS|INNER|JOIN|WHERE|GROUP|HAVING|ORDER|LIMIT|\))\b|$)",
        flags=re.IGNORECASE,
    )
    for m in join_pat.finditer(cleaned_no_strings):
        raw_type = (m.group(1) or "INNER").upper()
        if "LEFT" in raw_type:
            jtype = "LEFT"
        elif "RIGHT" in raw_type:
            jtype = "RIGHT"
        elif "FULL" in raw_type:
            jtype = "FULL"
        elif "CROSS" in raw_type:
            jtype = "CROSS"
        else:
            jtype = "INNER"
        right_tbl = m.group(2).lower()
        on_expr = " ".join(m.group(4).split())
        # Resolve alias prefixes inside ON clause to canonical table names
        resolved_on = _resolve_expr_aliases(on_expr, aliases)
        # Infer left table from ON clause
        ref_tbls = [
            t for t in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.[a-zA-Z_][a-zA-Z0-9_]*", resolved_on)
            if t in KNOWN_TABLES
        ]
        left_tbl = next((t for t in ref_tbls if t != right_tbl), right_tbl)
        joins.append(
            {
                "join_type": jtype,
                "left_table": left_tbl,
                "right_table": right_tbl,
                "on": resolved_on,
            }
        )

    # Resolve all referenced columns across entire query
    columns: List[str] = []
    seen_cols: Set[str] = set()

    def _add_col(col_ref: str) -> None:
        if col_ref not in seen_cols:
            seen_cols.add(col_ref)
            columns.append(col_ref)

    # 1. Qualified columns (alias.col or table.col)
    for m in re.finditer(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b", cleaned_no_strings):
        prefix = m.group(1).lower()
        col = m.group(2).lower()
        tbl = aliases.get(prefix, prefix)
        if tbl in KNOWN_TABLES and col in SCHEMA_METADATA[tbl]["columns"]:
            _add_col(f"{tbl}.{col}")

    # 2. Unqualified columns belonging uniquely to tables in query (or any single schema match)
    for tok in tokenize_sql(cleaned_no_strings):
        if tok.kind != "WORD":
            continue
        w = tok.value.lower()
        if w.upper() in SQL_KEYWORDS or w in KNOWN_TABLES or w in aliases or w in cte_names:
            continue
        candidate_tables = COLUMN_TO_TABLES.get(w, [])
        if not candidate_tables:
            continue
        matching_in_query = [t for t in tables_ordered if t in candidate_tables]
        if len(matching_in_query) == 1:
            _add_col(f"{matching_in_query[0]}.{w}")
        elif len(matching_in_query) > 1:
            for t in matching_in_query:
                _add_col(f"{t}.{w}")

    # SELECT items & aliases
    select_raw = slices.get("SELECT", "")
    has_distinct = bool(re.match(r"^\s*DISTINCT\b", select_raw, flags=re.IGNORECASE))
    select_body = re.sub(r"^\s*DISTINCT\s+", "", select_raw, flags=re.IGNORECASE)
    select_items = _split_top_level(select_body, ",") if select_body else []
    select_aliases: Dict[str, str] = {}
    for item in select_items:
        m_as = re.match(r"^(.*?)\s+AS\s+([a-zA-Z_][a-zA-Z0-9_]*)$", item.strip(), flags=re.IGNORECASE)
        if m_as:
            expr = _resolve_expr_aliases(m_as.group(1).strip(), aliases, tables_ordered)
            alias = m_as.group(2).lower()
            select_aliases[alias] = expr

    # WHERE & HAVING
    where_clause = slices.get("WHERE", "")
    where_predicates = [
        _resolve_expr_aliases(p, aliases, tables_ordered)
        for p in _split_top_level_and(where_clause)
    ] if where_clause else []

    having_clause = slices.get("HAVING", "")
    having_predicates = [
        _resolve_expr_aliases(p, aliases, tables_ordered)
        for p in _split_top_level_and(having_clause)
    ] if having_clause else []

    # Aggregations and window functions across whole SQL
    agg_found: List[str] = []
    for agg in sorted(AGG_FUNCTIONS):
        if re.search(rf"\b{agg}\s*\(", cleaned_no_strings, flags=re.IGNORECASE):
            agg_found.append(agg)
    win_found: List[str] = []
    for wf in sorted(WINDOW_FUNCTIONS):
        if re.search(rf"\b{wf}\s*\(", cleaned_no_strings, flags=re.IGNORECASE):
            win_found.append(wf)
    has_window = bool(win_found) or bool(re.search(r"\bOVER\s*\(", cleaned_no_strings, flags=re.IGNORECASE))

    # GROUP BY
    group_raw = slices.get("GROUP_BY", "")
    group_by: List[str] = []
    if group_raw:
        for g in _split_top_level(group_raw, ","):
            g_res = _resolve_expr_aliases(g, aliases, tables_ordered).lower()
            group_by.append(select_aliases.get(g_res, g_res))

    # ORDER BY
    order_raw = slices.get("ORDER_BY", "")
    order_by: List[Dict[str, str]] = []
    if order_raw:
        for o in _split_top_level(order_raw, ","):
            m_dir = re.match(r"^(.*?)\s+(ASC|DESC)\s*$", o.strip(), flags=re.IGNORECASE)
            if m_dir:
                col_expr = m_dir.group(1).strip()
                direction = m_dir.group(2).upper()
            else:
                col_expr = o.strip()
                direction = "ASC"
            col_res = _resolve_expr_aliases(col_expr, aliases, tables_ordered).lower()
            order_by.append({"column": col_res, "direction": direction})

    # LIMIT
    limit_val: Optional[int] = None
    limit_raw = slices.get("LIMIT", "")
    if limit_raw:
        m_lim = re.match(r"^\s*(\d+)", limit_raw)
        if m_lim:
            limit_val = int(m_lim.group(1))

    # Subquery / set-op / NULL handling checks
    select_count = len(re.findall(r"\bSELECT\b", cleaned_no_strings, flags=re.IGNORECASE))
    has_subquery = select_count > 1 and not has_cte or ("(" in where_clause and "SELECT" in where_clause.upper()) or (
        "(" in slices.get("FROM", "") and "SELECT" in slices.get("FROM", "").upper()
    )
    has_null_handling = bool(
        re.search(r"\b(COALESCE|IFNULL|NULLIF)\s*\(|\bIS\s+(?:NOT\s+)?NULL\b", cleaned_no_strings, flags=re.IGNORECASE)
    )
    has_set_op = bool(re.search(r"\b(UNION|INTERSECT|EXCEPT)\b", cleaned_no_strings, flags=re.IGNORECASE))

    return ParsedSQL(
        raw_sql=sql,
        normalized_sql=norm,
        tables=tables_ordered,
        aliases=aliases,
        cte_names=cte_names,
        columns=columns,
        select_items=select_items,
        select_aliases=select_aliases,
        joins=joins,
        where_clause=where_clause,
        where_predicates=where_predicates,
        having_clause=having_clause,
        having_predicates=having_predicates,
        aggregations=agg_found,
        window_functions=win_found,
        group_by=group_by,
        order_by=order_by,
        limit=limit_val,
        has_subquery=has_subquery,
        has_window=has_window,
        has_cte=has_cte,
        has_distinct=has_distinct,
        has_null_handling=has_null_handling,
        has_set_op=has_set_op,
    )


def _resolve_expr_aliases(
    expr: str, aliases: Dict[str, str], tables_in_query: Optional[List[str]] = None
) -> str:
    """Resolve `alias.col` -> `table.col` and optionally qualify unique column names."""
    def _repl_qualified(match: re.Match[str]) -> str:
        prefix = match.group(1).lower()
        col = match.group(2).lower()
        tbl = aliases.get(prefix, prefix)
        return f"{tbl}.{col}"

    resolved = re.sub(
        r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b",
        _repl_qualified,
        expr.strip(),
    )
    if tables_in_query and len(tables_in_query) == 1:
        only_tbl = tables_in_query[0]
        tbl_cols = set(SCHEMA_METADATA.get(only_tbl, {}).get("columns", {}).keys())
        # Qualify bare column names if not already dotted
        def _repl_bare(m: re.Match[str]) -> str:
            w = m.group(0)
            low = w.lower()
            if low in tbl_cols and w.upper() not in SQL_KEYWORDS:
                return f"{only_tbl}.{low}"
            return w

        resolved = re.sub(r"(?<!\.)\b([a-zA-Z_][a-zA-Z0-9_]*)\b(?!\s*\()", _repl_bare, resolved)
    return " ".join(resolved.split())
