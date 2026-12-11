"""Command-line interface for running NL2SQL evaluations and serving the dashboard."""

from __future__ import annotations

import argparse
import json
import os
import sys

from nl2sql_eval.config import EvalConfig
from nl2sql_eval.pipeline.nl2sql_engine import NL2SQLEngine
from nl2sql_eval.pipeline.runner import compare_runs, run_full_evaluation
from nl2sql_eval.server import create_server
from nl2sql_eval.storage.store import EvaluationStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Advanced NL2SQL Evaluation Engine CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run full golden dataset evaluation")
    p_run.add_argument("--model", default="nl2sql-improved-v2", help="Model profile name")
    p_run.add_argument("--prompt-version", default="v2.0", help="Prompt version tag")
    p_run.add_argument("--name", default=None, help="Run display name")
    p_run.add_argument("--k", type=int, default=5, help="Retrieval K")
    p_run.add_argument("--llm-judge", action="store_true", help="Enable Gemini LLM judge")

    sub.add_parser("list-runs", help="List persisted evaluation runs")

    p_cmp = sub.add_parser("compare", help="Compare two evaluation runs")
    p_cmp.add_argument("--before", required=True, help="Before run_id")
    p_cmp.add_argument("--after", required=True, help="After run_id")

    p_exec = sub.add_parser("execute", help="Execute and evaluate a single NL question")
    p_exec.add_argument("--question", required=True, help="Natural-language question")
    p_exec.add_argument("--sql", default=None, help="Optional custom generated SQL")
    p_exec.add_argument("--model", default="nl2sql-improved-v2", help="Model profile")

    p_srv = sub.add_parser("serve", help="Start Evaluation Dashboard web server")
    p_srv.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    p_srv.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))

    args = parser.parse_args(argv)
    store = EvaluationStore()

    if args.command == "run":
        eng = NL2SQLEngine(store=store)
        cfg = EvalConfig(
            retrieval_k=args.k,
            enable_llm_judge=args.llm_judge,
            generator_model=args.model,
        )
        res = run_full_evaluation(
            sql_generator_fn=lambda q: eng.generate_sql(
                q.natural_language_question, model_name=args.model
            ),
            config=cfg,
            run_name=args.name or f"{args.model} ({args.prompt_version})",
            model_name=args.model,
            prompt_version=args.prompt_version,
            store=store,
        )
        print(json.dumps({"run_id": res["run_id"], "summary": res["summary"]}, indent=2))
        return 0

    if args.command == "list-runs":
        runs = store.list_runs()
        print(json.dumps(runs, indent=2))
        return 0

    if args.command == "compare":
        ra = store.get_run(args.before)
        rb = store.get_run(args.after)
        if not ra or not rb:
            print("Run ID not found.", file=sys.stderr)
            return 1
        print(json.dumps(compare_runs(ra, rb), indent=2))
        return 0

    if args.command == "execute":
        eng = NL2SQLEngine(store=store)
        res = eng.execute_nl2sql(
            question_text=args.question,
            generated_sql=args.sql,
            model_name=args.model,
            save_evaluation=True,
        )
        print(json.dumps(res, indent=2))
        return 0

    if args.command == "serve":
        srv = create_server(host=args.host, port=args.port, store=store)
        print(f"Serving dashboard at http://{args.host}:{args.port}")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            srv.server_close()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
