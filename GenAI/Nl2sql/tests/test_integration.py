import json
import tempfile
import unittest
from pathlib import Path

from nl2sql_eval.config import EvalConfig
from nl2sql_eval.db.seed import ensure_snapshot_db
from nl2sql_eval.pipeline import NL2SQLEngine, compare_runs, run_full_evaluation
from nl2sql_eval.server import EvalAppContext
from nl2sql_eval.storage.store import EvaluationStore


class TestEndToEndIntegration(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = ensure_snapshot_db(Path(self.tmpdir.name) / "snap.db")
        self.store = EvaluationStore(Path(self.tmpdir.name) / "eval_history.db")
        self.engine = NL2SQLEngine(store=self.store, snapshot_db_path=self.db_path)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_auto_eval_on_nl2sql_execute_and_before_after(self):
        # 1. Execute single NL2SQL query matching Q001 -> auto-saves evaluation
        res = self.engine.execute_nl2sql(
            question_text="How many customers are in each customer segment?",
            model_name="nl2sql-improved-v2",
            save_evaluation=True,
        )
        self.assertTrue(res["has_reference"])
        self.assertIsNotNone(res["saved_evaluation_id"])
        self.assertTrue(res["evaluation"]["correctness"]["execution_accuracy"])
        self.assertEqual(len(self.store.list_recent_executions()), 1)

        # 2. Run baseline v1 vs improved v2 on subset and compare
        subset = ["Q001", "Q004", "Q010", "Q016", "Q026", "Q033", "Q034"]
        r1 = run_full_evaluation(
            sql_generator_fn=lambda q: self.engine.generate_sql(q.natural_language_question, "nl2sql-baseline-v1"),
            config=EvalConfig(generator_model="nl2sql-baseline-v1"),
            run_name="Baseline v1",
            model_name="nl2sql-baseline-v1",
            prompt_version="v1.0",
            store=self.store,
            snapshot_db_path=self.db_path,
            question_ids=subset,
        )
        r2 = run_full_evaluation(
            sql_generator_fn=lambda q: self.engine.generate_sql(q.natural_language_question, "nl2sql-improved-v2"),
            config=EvalConfig(generator_model="nl2sql-improved-v2"),
            run_name="Improved v2",
            model_name="nl2sql-improved-v2",
            prompt_version="v2.0",
            store=self.store,
            snapshot_db_path=self.db_path,
            question_ids=subset,
        )
        self.assertGreater(
            r2["summary"]["overall_composite_score"],
            r1["summary"]["overall_composite_score"],
        )
        cmp = compare_runs(r1, r2)
        self.assertGreater(cmp["improved_count"], 0)
        self.assertEqual(cmp["regressed_count"], 0)

    def test_http_server_and_api_routes(self):
        ctx = EvalAppContext(store=self.store, snapshot_db_path=self.db_path)
        ctx.ensure_seeded_runs()

        status, _, raw = ctx.dispatch_get("/api/health")
        self.assertEqual(status, 200)
        health = json.loads(raw.decode("utf-8"))
        self.assertEqual(health["status"], "ok")
        self.assertIn("deepseek_configured", health)

        status, _, raw = ctx.dispatch_get("/api/runs")
        self.assertEqual(status, 200)
        runs = json.loads(raw.decode("utf-8"))["runs"]
        self.assertGreaterEqual(len(runs), 2)

        status, _, raw = ctx.dispatch_get(
            f"/api/compare?before={runs[-1]['run_id']}&after={runs[0]['run_id']}"
        )
        self.assertEqual(status, 200)
        cmp = json.loads(raw.decode("utf-8"))
        self.assertIn("metric_deltas", cmp)

        status, _, raw = ctx.dispatch_get("/")
        self.assertEqual(status, 200)
        self.assertIn("Advanced NL2SQL Evaluation Engine", raw.decode("utf-8"))

        status, _, raw = ctx.dispatch_post(
            "/api/nl2sql/execute",
            {
                "natural_language_question": "List the top 3 customers by total completed spending.",
                "model_name": "nl2sql-improved-v2",
            },
        )
        self.assertEqual(status, 200)
        payload = json.loads(raw.decode("utf-8"))
        self.assertTrue(payload["has_reference"])
        self.assertTrue(payload["evaluation"]["correctness"]["execution_accuracy"])


if __name__ == "__main__":
    unittest.main()
