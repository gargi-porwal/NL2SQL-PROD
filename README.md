# Advanced NL2SQL Evaluation Engine

A comprehensive, zero-external-dependency NL2SQL evaluation suite and interactive diagnostic dashboard built in Python 3.14 + SQLite.

## Capabilities

1. **42-Question Golden Evaluation Dataset** ([`golden_dataset.py`](nl2sql_eval/dataset/golden_dataset.py)) across `easy`, `medium`, and `hard` levels covering `aggregation`, `joins`, `date_filters`, `subqueries`, `ranking`, `null_handling`, and `multi_table_analytics`.
2. **SQL Correctness Evaluation** ([`correctness.py`](nl2sql_eval/evaluators/correctness.py)): Normalized SQL Exact Match, SQL Syntax Validity, Read-only Execution Accuracy, Clause/AST Structural Similarity, Deterministic Result Set Comparison, SQL Safety, and Perturbed Test-Suite Accuracy.
3. **Natural Language Intent Alignment** ([`intent.py`](nl2sql_eval/evaluators/intent.py)): 10 independent 0–100 dimensions (`metric`, `table_selection`, `column_selection`, `join`, `filter`, `date_range`, `aggregation`, `grouping`, `sorting`, `limit`) with configurable weights and exact missing/incorrect requirement detection.
4. **Deterministic Result Comparison** ([`result.py`](nl2sql_eval/evaluators/result.py)): Compares columns, values, missing/extra/duplicate rows, configurable floating-point tolerance, strict NULL semantics, and order relevance.
5. **Retrieval Evaluation** ([`retrieval.py`](nl2sql_eval/evaluators/retrieval.py)): Compares **BM25**, **Vector**, **RRF**, and **Reranked** strategies on Table Recall@K, Table Precision@K, Column Recall@K, Column Precision@K, MRR, NDCG@K, and Join-path Accuracy.
6. **Optional Gemini LLM-as-a-Judge** ([`llm_judge.py`](nl2sql_eval/evaluators/llm_judge.py)): Low-temperature structured JSON judgment with evidence verification, uncertain-vs-verified status, same-model bias warning, and honest `UNAVAILABLE` reporting when `GEMINI_API_KEY` is not set.
7. **Composite Diagnostic Score** ([`composite.py`](nl2sql_eval/evaluators/composite.py)): Configurable `35/25/15/10/10/5` weights with critical-missing safeguards (labeled explicitly as an internal diagnostic metric).
8. **14-Category Error Classifier** ([`error_classifier.py`](nl2sql_eval/evaluators/error_classifier.py)).
9. **Interactive Evaluation Dashboard & REST API** ([`server.py`](nl2sql_eval/server.py)) with historical run persistence ([`store.py`](nl2sql_eval/storage/store.py)), filtering, case inspector, before/after run comparison, and auto-evaluating NL2SQL execution.

## Quick Start (Local)

```bash
# 1. (Optional) Paste your DeepSeek API key into .env
#    DEEPSEEK_API_KEY=your_key_here

# 2. Run full deterministic test suite
python3 -m unittest discover -s tests -v

# 3. Run CLI evaluation
python3 -m nl2sql_eval.cli run --model nl2sql-improved-v2 --prompt-version v2.0

# 4. Launch Evaluation Dashboard at http://127.0.0.1:8080
python3 -m nl2sql_eval.cli serve --port 8080
```

## Run with Docker

```bash
# 1. Paste your DeepSeek API key into .env (leave empty if unused)
# 2. Build and start the container
docker compose up --build -d

# 3. Open http://127.0.0.1:8080 in your browser
```
