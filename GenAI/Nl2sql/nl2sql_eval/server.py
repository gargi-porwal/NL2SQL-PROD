"""HTTP REST API server and static Evaluation Dashboard host."""

from __future__ import annotations

import json
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from nl2sql_eval.config import EvalConfig
from nl2sql_eval.dataset.golden_dataset import load_golden_dataset
from nl2sql_eval.db.schema import SCHEMA_METADATA
from nl2sql_eval.db.seed import ensure_snapshot_db
from nl2sql_eval.pipeline.nl2sql_engine import NL2SQLEngine
from nl2sql_eval.pipeline.runner import compare_runs, run_full_evaluation
from nl2sql_eval.storage.store import EvaluationStore

STATIC_DIR = Path(__file__).resolve().parent / "static"


class EvalAppContext:
    """Shared application state for the HTTP API handlers."""

    def __init__(
        self,
        store: Optional[EvaluationStore] = None,
        snapshot_db_path: Optional[Path] = None,
    ) -> None:
        self.db_path = ensure_snapshot_db(snapshot_db_path)
        self.store = store or EvaluationStore()
        self.engine = NL2SQLEngine(store=self.store, snapshot_db_path=self.db_path)

    def ensure_seeded_runs(self) -> None:
        """Seed initial baseline & improved runs if store has no runs yet."""
        if not self.store.list_runs(limit=1):
            for m_name, p_ver, r_name in [
                ("nl2sql-baseline-v1", "v1.0", "Baseline Prompt v1"),
                ("nl2sql-improved-v2", "v2.0", "Retrieval-Augmented v2"),
            ]:
                run_full_evaluation(
                    sql_generator_fn=lambda q, m=m_name: self.engine.generate_sql(
                        q.natural_language_question, model_name=m
                    ),
                    config=EvalConfig(generator_model=m_name),
                    run_name=r_name,
                    model_name=m_name,
                    prompt_version=p_ver,
                    store=self.store,
                    snapshot_db_path=self.db_path,
                )

    def dispatch_get(self, raw_path: str) -> tuple[int, str, bytes]:
        """Handle GET routes and return (status, content_type, payload_bytes)."""
        parsed = urlparse(raw_path)
        path = parsed.path

        static_map = {
            "/": (STATIC_DIR / "index.html", "text/html; charset=utf-8"),
            "/index.html": (STATIC_DIR / "index.html", "text/html; charset=utf-8"),
            "/styles.css": (STATIC_DIR / "styles.css", "text/css; charset=utf-8"),
            "/app.js": (STATIC_DIR / "app.js", "application/javascript; charset=utf-8"),
        }
        if path in static_map:
            fpath, ctype = static_map[path]
            if not fpath.exists():
                return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Not found"}).encode("utf-8")
            return HTTPStatus.OK, ctype, fpath.read_bytes()

        if path == "/api/health":
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({
                "status": "ok",
                "snapshot_db": str(self.db_path),
                "gemini_configured": bool(os.environ.get("GEMINI_API_KEY")),
                "deepseek_configured": bool(os.environ.get("DEEPSEEK_API_KEY")),
            }).encode("utf-8")

        if path == "/api/dataset":
            questions = load_golden_dataset(self.db_path, populate_results=True)
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({
                "count": len(questions),
                "questions": [q.to_dict() for q in questions],
                "schema": SCHEMA_METADATA,
            }).encode("utf-8")

        if path == "/api/runs":
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({
                "runs": self.store.list_runs(limit=50)
            }).encode("utf-8")

        m_run = re.match(r"^/api/runs/([a-zA-Z0-9_-]+)$", path)
        if m_run:
            run = self.store.get_run(m_run.group(1))
            if not run:
                return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": "Run not found"}).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(run).encode("utf-8")

        if path == "/api/compare":
            qs = parse_qs(parsed.query)
            before_id = (qs.get("before") or [None])[0]
            after_id = (qs.get("after") or [None])[0]
            if not before_id or not after_id:
                return HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", json.dumps({
                    "error": "Query parameters 'before' and 'after' run_id are required."
                }).encode("utf-8")
            run_a = self.store.get_run(before_id)
            run_b = self.store.get_run(after_id)
            if not run_a or not run_b:
                return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({
                    "error": "One or both run IDs were not found."
                }).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(compare_runs(run_a, run_b)).encode("utf-8")

        if path == "/api/executions":
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps({
                "executions": self.store.list_recent_executions(limit=50)
            }).encode("utf-8")

        return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": f"Unknown route: {path}"}).encode("utf-8")

    def dispatch_post(self, raw_path: str, body: Dict[str, Any]) -> tuple[int, str, bytes]:
        """Handle POST routes and return (status, content_type, payload_bytes)."""
        path = urlparse(raw_path).path

        if path == "/api/runs":
            model_name = body.get("model_name", "nl2sql-improved-v2")
            prompt_version = body.get(
                "prompt_version",
                "v1.0" if "baseline" in model_name else "v2.0",
            )
            run_name = body.get("run_name") or f"{model_name} ({prompt_version})"
            enable_llm_judge = bool(body.get("enable_llm_judge", False))
            retrieval_k = int(body.get("retrieval_k", 5))
            float_tol = float(body.get("float_abs_tol", 1e-4))
            question_ids = body.get("question_ids")
            sql_overrides: Dict[str, str] = body.get("sql_overrides") or {}

            cfg = EvalConfig(
                retrieval_k=retrieval_k,
                float_abs_tol=float_tol,
                float_rel_tol=float_tol,
                enable_llm_judge=enable_llm_judge,
                judge_provider=str(body.get("judge_provider") or "auto"),
                generator_model=model_name,
                gemini_api_key=body.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or None,
                deepseek_api_key=body.get("deepseek_api_key") or os.environ.get("DEEPSEEK_API_KEY") or None,
            )
            if "composite_weights" in body and isinstance(body["composite_weights"], dict):
                cfg.composite_weights = body["composite_weights"]
            try:
                cfg.validate()
            except ValueError as exc:
                return HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", json.dumps({"error": str(exc)}).encode("utf-8")

            def _gen(q) -> str:
                if q.question_id in sql_overrides:
                    return sql_overrides[q.question_id]
                chosen_key = (
                    cfg.deepseek_api_key
                    if model_name.strip().lower() == "deepseek-live"
                    else cfg.gemini_api_key
                )
                return self.engine.generate_sql(
                    q.natural_language_question,
                    model_name=model_name,
                    api_key=chosen_key,
                )

            try:
                result = run_full_evaluation(
                    sql_generator_fn=_gen,
                    config=cfg,
                    run_name=run_name,
                    model_name=model_name,
                    prompt_version=prompt_version,
                    store=self.store,
                    snapshot_db_path=self.db_path,
                    question_ids=question_ids,
                )
            except Exception as exc:
                return HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", json.dumps({"error": str(exc)}).encode("utf-8")
            return HTTPStatus.CREATED, "application/json; charset=utf-8", json.dumps(result).encode("utf-8")

        if path == "/api/nl2sql/execute":
            question_text = str(body.get("natural_language_question") or "").strip()
            if not question_text:
                return HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", json.dumps({
                    "error": "natural_language_question is required."
                }).encode("utf-8")
            generated_sql = body.get("generated_sql")
            model_name = body.get("model_name", "nl2sql-improved-v2")
            question_id = body.get("question_id")
            enable_llm_judge = bool(body.get("enable_llm_judge", False))

            eng = NL2SQLEngine(
                config=EvalConfig(
                    generator_model=model_name,
                    enable_llm_judge=enable_llm_judge,
                    judge_provider=str(body.get("judge_provider") or "auto"),
                    gemini_api_key=body.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or None,
                    deepseek_api_key=body.get("deepseek_api_key") or os.environ.get("DEEPSEEK_API_KEY") or None,
                ),
                store=self.store,
                snapshot_db_path=self.db_path,
            )
            try:
                res = eng.execute_nl2sql(
                    question_text=question_text,
                    generated_sql=generated_sql,
                    model_name=model_name,
                    question_id=question_id,
                    save_evaluation=True,
                )
            except Exception as exc:
                return HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", json.dumps({"error": str(exc)}).encode("utf-8")
            return HTTPStatus.OK, "application/json; charset=utf-8", json.dumps(res).encode("utf-8")

        return HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", json.dumps({"error": f"Unknown route: {path}"}).encode("utf-8")


def create_handler_class(ctx: EvalAppContext):
    """Build a request handler bound to EvalAppContext."""

    class EvalRequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            if os.environ.get("NL2SQL_QUIET_HTTP") == "1":
                return
            super().log_message(format, *args)

        def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                return {}
            raw = self.rfile.read(length).decode("utf-8")
            return json.loads(raw) if raw.strip() else {}

        def do_GET(self) -> None:
            status, ctype, data = ctx.dispatch_get(self.path)
            self._send_bytes(status, ctype, data)

        def do_POST(self) -> None:
            try:
                body = self._read_json_body()
            except json.JSONDecodeError as exc:
                self._send_bytes(
                    HTTPStatus.BAD_REQUEST,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"Invalid JSON: {exc}"}).encode("utf-8"),
                )
                return
            status, ctype, data = ctx.dispatch_post(self.path, body)
            self._send_bytes(status, ctype, data)

    return EvalRequestHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8080,
    store: Optional[EvaluationStore] = None,
    snapshot_db_path: Optional[Path] = None,
) -> ThreadingHTTPServer:
    """Create the configured HTTP server without blocking."""
    ctx = EvalAppContext(store=store, snapshot_db_path=snapshot_db_path)
    ctx.ensure_seeded_runs()
    handler_cls = create_handler_class(ctx)
    return ThreadingHTTPServer((host, port), handler_cls)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    host = os.environ.get("HOST", "127.0.0.1")
    server = create_server(host=host, port=port)
    print(f"NL2SQL Evaluation Dashboard running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
