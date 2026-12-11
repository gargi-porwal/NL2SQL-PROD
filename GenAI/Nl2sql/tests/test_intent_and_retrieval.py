import unittest

from nl2sql_eval.dataset import load_golden_dataset
from nl2sql_eval.evaluators.intent import evaluate_intent_alignment
from nl2sql_eval.evaluators.retrieval import evaluate_retrieval


class TestIntentAndRetrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.questions = {q.question_id: q for q in load_golden_dataset(populate_results=False)}

    def test_intent_10_dimensions_perfect_and_missing_requirements(self):
        q = self.questions["Q016"]  # Q4 2025 paid payment amount by payment method
        perfect = evaluate_intent_alignment(q, q.reference_sql)
        self.assertEqual(len(perfect.dimension_scores), 10)
        self.assertEqual(perfect.overall_score, 100.0)
        self.assertEqual(perfect.missing_requirements, [])

        # Missing date range + wrong LIMIT
        flawed_sql = "SELECT payment_method, SUM(amount) AS total_paid FROM payments GROUP BY payment_method LIMIT 2;"
        flawed = evaluate_intent_alignment(q, flawed_sql)
        self.assertLess(flawed.dimension_scores["date_range_correctness"], 50.0)
        self.assertLess(flawed.dimension_scores["filter_correctness"], 50.0)
        self.assertLess(flawed.dimension_scores["limit_correctness"], 100.0)
        self.assertLess(flawed.overall_score, 85.0)
        self.assertTrue(len(flawed.missing_requirements) > 0)
        self.assertTrue(len(flawed.incorrect_requirements) > 0)

    def test_retrieval_compares_all_4_strategies(self):
        q = self.questions["Q041"]  # Multi-table: customers, orders, order_items, products
        rep = evaluate_retrieval(q, k=5)
        self.assertEqual(set(rep.strategies.keys()), {"bm25", "vector", "rrf", "reranked"})
        for strat_name, m in rep.strategies.items():
            self.assertGreaterEqual(m.table_recall_at_k, 0.0)
            self.assertLessEqual(m.table_recall_at_k, 100.0)
            self.assertGreaterEqual(m.ndcg_at_k, 0.0)
            self.assertGreaterEqual(m.mrr, 0.0)
            self.assertGreaterEqual(m.join_path_accuracy, 0.0)
        # Reranked should achieve strong recall on multi-table query
        self.assertGreaterEqual(rep.strategies["reranked"].table_recall_at_k, 75.0)


if __name__ == "__main__":
    unittest.main()
