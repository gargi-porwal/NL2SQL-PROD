import unittest
from nl2sql_eval.dataset import load_golden_dataset

REQUIRED_FIELDS = {
    "question_id",
    "natural_language_question",
    "difficulty_level",
    "expected_intent",
    "required_tables",
    "required_columns",
    "required_joins",
    "expected_metrics",
    "expected_filters",
    "expected_group_by",
    "expected_order_by",
    "expected_limit",
    "reference_sql",
    "expected_result",
    "evaluation_category",
}


class TestGoldenDataset(unittest.TestCase):
    def test_dataset_count_fields_and_execution(self):
        questions = load_golden_dataset(populate_results=True)
        self.assertGreaterEqual(len(questions), 35)
        self.assertEqual(len(questions), 42)

        difficulties = set()
        categories = set()
        seen_ids = set()
        for q in questions:
            d = q.to_dict()
            self.assertTrue(REQUIRED_FIELDS.issubset(d.keys()))
            self.assertNotIn(q.question_id, seen_ids)
            seen_ids.add(q.question_id)
            difficulties.add(q.difficulty_level)
            categories.add(q.evaluation_category)
            self.assertGreater(q.expected_result["row_count"], 0, f"{q.question_id} returned 0 rows")

        self.assertEqual(difficulties, {"easy", "medium", "hard"})
        self.assertEqual(
            categories,
            {
                "aggregation",
                "joins",
                "date_filters",
                "subqueries",
                "ranking",
                "null_handling",
                "multi_table_analytics",
            },
        )


if __name__ == "__main__":
    unittest.main()
