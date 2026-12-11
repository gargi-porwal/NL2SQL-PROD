import unittest
from nl2sql_eval.evaluators.result import compare_results


class TestResultComparison(unittest.TestCase):
    def test_exact_match_and_float_tolerance(self):
        res = compare_results(
            expected_columns=["segment", "avg_val"],
            expected_rows=[("Enterprise", 100.1234), ("SMB", 50.0)],
            generated_columns=["segment", "avg_val"],
            generated_rows=[("SMB", 50.00001), ("Enterprise", 100.12344)],
            order_relevant=False,
            abs_tol=1e-4,
            rel_tol=1e-4,
        )
        self.assertTrue(res.execution_accuracy)
        self.assertEqual(res.result_correctness_score, 100.0)
        self.assertEqual(res.missing_rows, [])
        self.assertEqual(res.extra_rows, [])

    def test_order_relevance(self):
        res = compare_results(
            expected_columns=["id", "val"],
            expected_rows=[(1, 200), (2, 100)],
            generated_columns=["id", "val"],
            generated_rows=[(2, 100), (1, 200)],
            order_relevant=True,
        )
        self.assertFalse(res.execution_accuracy)
        self.assertFalse(res.order_matched)
        self.assertLess(res.result_correctness_score, 100.0)

    def test_duplicate_missing_extra_and_null_handling(self):
        # NULL != 0 and duplicate row detection
        res = compare_results(
            expected_columns=["name", "score"],
            expected_rows=[("Alice", None), ("Bob", 4.5)],
            generated_columns=["name", "score"],
            generated_rows=[("Alice", 0), ("Bob", 4.5), ("Bob", 4.5), ("Eve", 3.0)],
            order_relevant=False,
        )
        self.assertFalse(res.execution_accuracy)
        self.assertEqual(res.missing_rows, [["Alice", None]])
        self.assertGreaterEqual(len(res.extra_rows), 2)
        self.assertEqual(res.duplicate_rows, [["Bob", 4.5]])
        self.assertGreater(res.null_mismatches, 0)


if __name__ == "__main__":
    unittest.main()
