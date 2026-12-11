"""Schema retrieval engine and evaluator comparing BM25, Vector, RRF, and Reranked results."""

from __future__ import annotations

import math
import re
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Set, Tuple

from nl2sql_eval.dataset.golden_dataset import GoldenQuestion
from nl2sql_eval.db.schema import JOIN_GRAPH, SCHEMA_METADATA


def _tokenize(text: str) -> List[str]:
    """Tokenize snake_case, camelCase, and prose into normalized lowercase terms."""
    expanded = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    expanded = expanded.replace("_", " ").replace(".", " ")
    raw = re.findall(r"[a-z0-9]+", expanded.lower())
    # Lightweight stemming for plural/verb alignment
    tokens: List[str] = []
    for w in raw:
        tokens.append(w)
        if len(w) > 4 and w.endswith("ies"):
            tokens.append(w[:-3] + "y")
        elif len(w) > 4 and w.endswith("ing"):
            tokens.append(w[:-3])
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            tokens.append(w[:-1])
    return tokens


def _char_ngrams(text: str, n: int = 3) -> Counter:
    clean = re.sub(r"[^a-z0-9 ]+", " ", text.lower().replace("_", " "))
    padded = f" {clean} "
    counts: Counter = Counter()
    for i in range(max(0, len(padded) - n + 1)):
        counts[padded[i : i + n]] += 1
    return counts


@dataclass
class SchemaDocument:
    doc_id: str  # table name or "table.column"
    kind: str  # "table" | "column"
    table_name: str
    text: str
    tokens: List[str]
    vector: Dict[str, float]


class SchemaRetrieverSuite:
    """Implements BM25, Vector, RRF, and FK-aware Reranker over schema tables & columns."""

    def __init__(self) -> None:
        self.table_docs: List[SchemaDocument] = []
        self.column_docs: List[SchemaDocument] = []
        self._build_corpus()

    def _build_corpus(self) -> None:
        raw_table_docs: List[Tuple[str, str]] = []
        raw_col_docs: List[Tuple[str, str, str]] = []

        for tbl, meta in SCHEMA_METADATA.items():
            syns = " ".join(meta.get("synonyms", []))
            cols_summary = " ".join(
                f"{cname} {cdesc}" for cname, cdesc in meta["columns"].items()
            )
            tbl_text = f"{tbl} {syns} {meta['description']} {cols_summary}"
            raw_table_docs.append((tbl, tbl_text))

            for cname, cdesc in meta["columns"].items():
                col_text = f"{tbl} {cname} {syns} {cdesc}"
                raw_col_docs.append((f"{tbl}.{cname}", tbl, col_text))

        self.table_docs = self._index_docs(raw_table_docs, kind="table")
        self.column_docs = self._index_docs(
            [(cid, txt) for cid, _, txt in raw_col_docs],
            kind="column",
            table_map={cid: tbl for cid, tbl, _ in raw_col_docs},
        )
        self._table_idf = self._compute_idf(self.table_docs)
        self._col_idf = self._compute_idf(self.column_docs)

    def _index_docs(
        self,
        items: List[Tuple[str, str]],
        kind: str,
        table_map: Dict[str, str] | None = None,
    ) -> List[SchemaDocument]:
        # Build TF-IDF vectors over words + char 3-grams for dense cosine similarity
        doc_features: List[Counter] = []
        df: Counter = Counter()
        tokenized_list: List[List[str]] = []

        for _, txt in items:
            toks = _tokenize(txt)
            tokenized_list.append(toks)
            feats = Counter(toks)
            for ng, cnt in _char_ngrams(txt, 3).items():
                feats[f"__ng_{ng}"] += 0.4 * cnt
            doc_features.append(feats)
            for k in feats.keys():
                df[k] += 1

        n_docs = len(items)
        docs: List[SchemaDocument] = []
        for idx, (doc_id, txt) in enumerate(items):
            vec: Dict[str, float] = {}
            norm_sq = 0.0
            for feat, tf in doc_features[idx].items():
                idf = math.log((n_docs + 1) / (df[feat] + 1)) + 1.0
                w = (1.0 + math.log(tf)) * idf if tf > 0 else 0.0
                vec[feat] = w
                norm_sq += w * w
            norm = math.sqrt(norm_sq) or 1.0
            vec = {k: v / norm for k, v in vec.items()}
            tbl_name = doc_id if kind == "table" else (table_map or {})[doc_id]
            docs.append(
                SchemaDocument(
                    doc_id=doc_id,
                    kind=kind,
                    table_name=tbl_name,
                    text=txt,
                    tokens=tokenized_list[idx],
                    vector=vec,
                )
            )
        return docs

    @staticmethod
    def _compute_idf(docs: List[SchemaDocument]) -> Dict[str, float]:
        n = len(docs)
        df: Counter = Counter()
        for d in docs:
            for t in set(d.tokens):
                df[t] += 1
        return {
            term: math.log(1.0 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def _bm25_scores(
        self, query_tokens: List[str], docs: List[SchemaDocument], idf: Dict[str, float]
    ) -> Dict[str, float]:
        k1 = 1.5
        b = 0.75
        avg_dl = sum(len(d.tokens) for d in docs) / max(len(docs), 1)
        scores: Dict[str, float] = {}
        for d in docs:
            tf_counts = Counter(d.tokens)
            dl = len(d.tokens)
            s = 0.0
            for q in query_tokens:
                if q not in tf_counts:
                    continue
                tf = tf_counts[q]
                term_idf = idf.get(q, 0.0)
                denom = tf + k1 * (1.0 - b + b * dl / max(avg_dl, 1.0))
                s += term_idf * (tf * (k1 + 1.0)) / max(denom, 1e-9)
            scores[d.doc_id] = s
        return scores

    def _vector_scores(
        self, query_text: str, docs: List[SchemaDocument]
    ) -> Dict[str, float]:
        q_toks = _tokenize(query_text)
        q_feats = Counter(q_toks)
        for ng, cnt in _char_ngrams(query_text, 3).items():
            q_feats[f"__ng_{ng}"] += 0.4 * cnt
        q_norm = math.sqrt(sum(v * v for v in q_feats.values())) or 1.0
        q_vec = {k: v / q_norm for k, v in q_feats.items()}

        scores: Dict[str, float] = {}
        for d in docs:
            dot = sum(qv * d.vector.get(k, 0.0) for k, qv in q_vec.items())
            scores[d.doc_id] = dot
        return scores

    @staticmethod
    def _rank_dict(scores: Dict[str, float]) -> List[Tuple[str, float]]:
        return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))

    @staticmethod
    def _rrf_fusion(
        ranked_lists: List[List[Tuple[str, float]]], rrf_k: int = 60
    ) -> List[Tuple[str, float]]:
        fused: Dict[str, float] = {}
        for rlist in ranked_lists:
            for rank_idx, (doc_id, _) in enumerate(rlist, start=1):
                fused[doc_id] = fused.get(doc_id, 0.0) + 1.0 / (rrf_k + rank_idx)
        return sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))

    def retrieve_all_strategies(
        self, question_text: str, top_k_tables: int = 5, top_k_columns: int = 8
    ) -> Dict[str, Dict[str, List[Tuple[str, float]]]]:
        """Run BM25, Vector, RRF, and Reranked retrieval independently."""
        q_tokens = _tokenize(question_text)
        q_low = question_text.lower()

        # Table retrieval
        bm25_t = self._rank_dict(self._bm25_scores(q_tokens, self.table_docs, self._table_idf))
        vec_t = self._rank_dict(self._vector_scores(question_text, self.table_docs))
        rrf_t = self._rrf_fusion([bm25_t, vec_t])

        # Reranked tables: boost exact table/synonym mentions and FK-bridge tables connecting top-2 tables
        rrf_t_map = dict(rrf_t)
        top_seeds = [t for t, _ in rrf_t[:2]]
        bridge_tables: Set[str] = set()
        if len(top_seeds) == 2:
            bridge_tables = set(_shortest_fk_path(top_seeds[0], top_seeds[1]))

        rerank_t_scores: Dict[str, float] = {}
        for doc in self.table_docs:
            base = rrf_t_map.get(doc.doc_id, 0.0)
            bonus = 0.0
            t_phrase = doc.doc_id.replace("_", " ")
            if t_phrase in q_low or doc.doc_id in q_low:
                bonus += 0.020
            for syn in SCHEMA_METADATA[doc.doc_id].get("synonyms", []):
                if syn.lower() in q_low:
                    bonus += 0.012
            if doc.doc_id in bridge_tables and doc.doc_id not in top_seeds:
                bonus += 0.015
            rerank_t_scores[doc.doc_id] = base + bonus
        reranked_t = self._rank_dict(rerank_t_scores)

        # Column retrieval
        bm25_c = self._rank_dict(self._bm25_scores(q_tokens, self.column_docs, self._col_idf))
        vec_c = self._rank_dict(self._vector_scores(question_text, self.column_docs))
        rrf_c = self._rrf_fusion([bm25_c, vec_c])

        # Reranked columns: boost columns belonging to reranked top-3 tables + exact column name match
        top3_reranked_tbls = {t for t, _ in reranked_t[:3]}
        rrf_c_map = dict(rrf_c)
        rerank_c_scores: Dict[str, float] = {}
        for doc in self.column_docs:
            base = rrf_c_map.get(doc.doc_id, 0.0)
            bonus = 0.0
            col_only = doc.doc_id.split(".")[1].replace("_", " ")
            if col_only in q_low:
                bonus += 0.018
            if doc.table_name in top3_reranked_tbls:
                bonus += 0.008
            rerank_c_scores[doc.doc_id] = base + bonus
        reranked_c = self._rank_dict(rerank_c_scores)

        return {
            "bm25": {"tables": bm25_t[:top_k_tables], "columns": bm25_c[:top_k_columns], "all_tables": bm25_t, "all_columns": bm25_c},
            "vector": {"tables": vec_t[:top_k_tables], "columns": vec_c[:top_k_columns], "all_tables": vec_t, "all_columns": vec_c},
            "rrf": {"tables": rrf_t[:top_k_tables], "columns": rrf_c[:top_k_columns], "all_tables": rrf_t, "all_columns": rrf_c},
            "reranked": {"tables": reranked_t[:top_k_tables], "columns": reranked_c[:top_k_columns], "all_tables": reranked_t, "all_columns": reranked_c},
        }


def _shortest_fk_path(start: str, goal: str) -> List[str]:
    """BFS shortest path in JOIN_GRAPH between two tables."""
    if start == goal:
        return [start]
    adj: Dict[str, List[str]] = {}
    for a, b in JOIN_GRAPH.keys():
        adj.setdefault(a, []).append(b)
    q = deque([[start]])
    visited = {start}
    while q:
        path = q.popleft()
        node = path[-1]
        for nxt in adj.get(node, []):
            if nxt == goal:
                return path + [nxt]
            if nxt not in visited:
                visited.add(nxt)
                q.append(path + [nxt])
    return []


def _recall_precision_mrr_ndcg(
    ranked_ids: List[str], relevant: Set[str], k: int
) -> Dict[str, float]:
    """Compute Recall@K, Precision@K, MRR, and NDCG@K deterministically."""
    if not relevant:
        return {"recall": 100.0, "precision": 100.0, "mrr": 100.0, "ndcg": 100.0}
    top_k = ranked_ids[:k]
    hits = [1 if doc_id in relevant else 0 for doc_id in top_k]
    num_hits = sum(hits)

    recall = (num_hits / len(relevant)) * 100.0
    precision = (num_hits / max(len(top_k), 1)) * 100.0

    # MRR across full ranked list (or top K if hit)
    mrr = 0.0
    for idx, doc_id in enumerate(ranked_ids, start=1):
        if doc_id in relevant:
            mrr = (1.0 / idx) * 100.0
            break

    # NDCG@K with binary relevance
    dcg = sum(rel / math.log2(idx + 2) for idx, rel in enumerate(hits))
    ideal_hits = [1] * min(len(relevant), k)
    idcg = sum(rel / math.log2(idx + 2) for idx, rel in enumerate(ideal_hits))
    ndcg = (dcg / idcg * 100.0) if idcg > 0 else 0.0

    return {
        "recall": round(recall, 2),
        "precision": round(precision, 2),
        "mrr": round(mrr, 2),
        "ndcg": round(ndcg, 2),
    }


def _compute_join_path_accuracy(
    retrieved_tables: List[str], question: GoldenQuestion
) -> float:
    """Measure whether retrieved top-K tables cover required join edges and form a valid FK path."""
    req_joins = question.required_joins
    if not req_joins:
        # Single-table query: join-path accuracy is 100 if required table(s) are retrieved
        req_t = set(question.required_tables)
        return 100.0 if req_t.issubset(set(retrieved_tables)) else 0.0

    ret_set = set(retrieved_tables)
    covered = 0
    for rj in req_joins:
        lt = rj["left_table"]
        rt = rj["right_table"]
        if lt in ret_set and rt in ret_set:
            if lt == rt or (lt, rt) in JOIN_GRAPH:
                covered += 1
    return round(100.0 * covered / len(req_joins), 2)


@dataclass
class RetrievalStrategyMetrics:
    strategy: str
    k: int
    table_recall_at_k: float
    table_precision_at_k: float
    column_recall_at_k: float
    column_precision_at_k: float
    table_mrr: float
    column_mrr: float
    mrr: float
    table_ndcg_at_k: float
    column_ndcg_at_k: float
    ndcg_at_k: float
    join_path_accuracy: float
    retrieved_tables: List[str] = field(default_factory=list)
    retrieved_columns: List[str] = field(default_factory=list)


@dataclass
class RetrievalEvaluationReport:
    """Comparison across BM25, Vector, RRF, and Reranked retrieval strategies."""

    k: int
    strategies: Dict[str, RetrievalStrategyMetrics]
    best_strategy: str
    schema_retrieval_quality: float  # 0-100 score for composite score (from reranked strategy)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


_SHARED_RETRIEVER = SchemaRetrieverSuite()


def evaluate_retrieval(
    question: GoldenQuestion,
    k: int = 5,
    retriever: SchemaRetrieverSuite | None = None,
) -> RetrievalEvaluationReport:
    """Evaluate BM25, Vector, RRF, and Reranked retrieval against ground-truth annotations."""
    ret = retriever or _SHARED_RETRIEVER
    col_k = max(k, len(question.required_columns), 5)
    raw = ret.retrieve_all_strategies(
        question.natural_language_question,
        top_k_tables=k,
        top_k_columns=col_k,
    )

    req_tables = set(question.required_tables)
    req_columns = set(question.required_columns)

    strategies_out: Dict[str, RetrievalStrategyMetrics] = {}
    for name in ("bm25", "vector", "rrf", "reranked"):
        all_t = [t for t, _ in raw[name]["all_tables"]]
        all_c = [c for c, _ in raw[name]["all_columns"]]
        top_t = all_t[:k]
        top_c = all_c[:col_k]

        tm = _recall_precision_mrr_ndcg(all_t, req_tables, k)
        cm = _recall_precision_mrr_ndcg(all_c, req_columns, col_k)
        jp_acc = _compute_join_path_accuracy(top_t, question)

        avg_mrr = round((tm["mrr"] + cm["mrr"]) / 2.0, 2)
        avg_ndcg = round((tm["ndcg"] + cm["ndcg"]) / 2.0, 2)

        strategies_out[name] = RetrievalStrategyMetrics(
            strategy=name,
            k=k,
            table_recall_at_k=tm["recall"],
            table_precision_at_k=tm["precision"],
            column_recall_at_k=cm["recall"],
            column_precision_at_k=cm["precision"],
            table_mrr=tm["mrr"],
            column_mrr=cm["mrr"],
            mrr=avg_mrr,
            table_ndcg_at_k=tm["ndcg"],
            column_ndcg_at_k=cm["ndcg"],
            ndcg_at_k=avg_ndcg,
            join_path_accuracy=jp_acc,
            retrieved_tables=top_t,
            retrieved_columns=top_c,
        )

    def _quality_score(m: RetrievalStrategyMetrics) -> float:
        return round(
            0.30 * m.table_recall_at_k
            + 0.25 * m.column_recall_at_k
            + 0.15 * m.ndcg_at_k
            + 0.15 * m.mrr
            + 0.15 * m.join_path_accuracy,
            2,
        )

    best_name = max(strategies_out.keys(), key=lambda s: _quality_score(strategies_out[s]))
    reranked_quality = _quality_score(strategies_out["reranked"])

    return RetrievalEvaluationReport(
        k=k,
        strategies=strategies_out,
        best_strategy=best_name,
        schema_retrieval_quality=reranked_quality,
    )
