import json
import os
import tempfile
import unittest
from pathlib import Path

from nl2sql_eval.dataset import load_golden_dataset
from nl2sql_eval.db.executor import SafeSQLExecutor
from nl2sql_eval.db.seed import ensure_snapshot_db
from nl2sql_eval.evaluators.composite import compute_composite_score
from nl2sql_eval.evaluators.correctness import evaluate_sql_correctness
from nl2sql_eval.evaluators.error_classifier import FAILURE_CATEGORIES, classify_failures
from nl2sql_eval.evaluators.intent import evaluate_intent_alignment
from nl2sql_eval.evaluators.llm_judge import evaluate_with_gemini_judge


class TestCompositeErrorAndJudge(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = ensure_snapshot_db(Path(self.tmpdir.name) / "snap.db")
        self.executor = SafeSQLExecutor(self.db_path)
        self.questions = {q.question_id: q for q in load_golden_dataset(self.db_path)}

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_composite_guard_when_components_missing(self):
        missing_comp = compute_composite_score(
            execution_correctness=None,
            intent_alignment=90.0,
            schema_retrieval_quality=80.0,
            sql_structural_correctness=85.0,
            result_quality=None,
            sql_safety=100.0,
        )
        self.assertFalse(missing_comp.computable)
        self.assertIsNone(missing_comp.composite_score)
        self.assertIn("execution_correctness", missing_comp.critical_missing_dimensions)
        self.assertIn("result_quality", missing_comp.critical_missing_dimensions)

        full_comp = compute_composite_score(
            execution_correctness=100.0,
            intent_alignment=100.0,
            schema_retrieval_quality=100.0,
            sql_structural_correctness=100.0,
            result_quality=100.0,
            sql_safety=100.0,
        )
        self.assertTrue(full_comp.computable)
        self.assertEqual(full_comp.composite_score, 100.0)
        self.assertIn("not a standardized industry benchmark", full_comp.diagnostic_notice.lower())

    def test_error_classifier_categories(self):
        self.assertEqual(len(FAILURE_CATEGORIES), 14)
        q = self.questions["Q010"]  # LEFT JOIN zero completed orders
        bad_sql = "SELECT c.customer_name, COUNT(o.order_id) FROM customers c JOIN orders o ON c.customer_id = o.customer_id WHERE o.status = 'completed' GROUP BY c.customer_name;"
        corr = evaluate_sql_correctness(q.reference_sql, bad_sql, self.executor, order_relevant=True)
        intent = evaluate_intent_alignment(q, bad_sql)
        fail = classify_failures(corr, intent)
        self.assertTrue(fail["has_failure"])
        self.assertIn("Incorrect join", fail["categories"])
        self.assertIn("Result mismatch", fail["categories"])

    def test_llm_judge_unavailable_and_same_model_guard(self):
        q = self.questions["Q001"]
        prev_gem = os.environ.pop("GEMINI_API_KEY", None)
        prev_ds = os.environ.pop("DEEPSEEK_API_KEY", None)
        try:
            unavail = evaluate_with_gemini_judge(
                question=q,
                generated_sql=q.reference_sql,
                generated_result=q.expected_result,
                reference_result=q.expected_result,
                api_key=None,
            )
            self.assertEqual(unavail.status, "UNAVAILABLE")
            self.assertIsNone(unavail.score)

            unavail_ds = evaluate_with_gemini_judge(
                question=q,
                generated_sql=q.reference_sql,
                generated_result=q.expected_result,
                reference_result=q.expected_result,
                provider="deepseek",
            )
            self.assertEqual(unavail_ds.status, "UNAVAILABLE")
            self.assertIn("DEEPSEEK_API_KEY", unavail_ds.error)
        finally:
            if prev_gem:
                os.environ["GEMINI_API_KEY"] = prev_gem
            if prev_ds:
                os.environ["DEEPSEEK_API_KEY"] = prev_ds

        # Mocked transport testing strict JSON, evidence, and same-model warning
        def fake_gemini(prompt, key, model, temp):
            return json.dumps({
                "score": 95,
                "verdict": "CORRECT",
                "missing_requirements": [],
                "incorrect_requirements": [],
                "reasoning": ["SELECT segment and COUNT(customer_id) GROUP BY segment matches reference SQL and rows."],
                "suggestions": [],
                "uncertain": False,
            })

        verified = evaluate_with_gemini_judge(
            question=q,
            generated_sql=q.reference_sql,
            generated_result=q.expected_result,
            reference_result=q.expected_result,
            api_key="dummy-key",
            judge_model="gemini-2.5-flash",
            generator_model="nl2sql-improved-v2",
            transport_fn=fake_gemini,
        )
        self.assertEqual(verified.status, "VERIFIED")
        self.assertTrue(verified.evidence_verified)
        self.assertFalse(verified.same_model_bias_warning)

        verified_ds = evaluate_with_gemini_judge(
            question=q,
            generated_sql=q.reference_sql,
            generated_result=q.expected_result,
            reference_result=q.expected_result,
            provider="deepseek",
            deepseek_api_key="dummy-ds-key",
            generator_model="nl2sql-improved-v2",
            transport_fn=fake_gemini,
        )
        self.assertEqual(verified_ds.status, "VERIFIED")
        self.assertEqual(verified_ds.model, "deepseek-chat")

        same_model = evaluate_with_gemini_judge(
            question=q,
            generated_sql=q.reference_sql,
            generated_result=q.expected_result,
            reference_result=q.expected_result,
            api_key="dummy-key",
            judge_model="gemini-2.5-flash",
            generator_model="gemini-2.5-flash",
            transport_fn=fake_gemini,
        )
        self.assertEqual(same_model.status, "UNCERTAIN")
        self.assertTrue(same_model.same_model_bias_warning)


if __name__ == "__main__":
    unittest.main()
