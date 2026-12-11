import tempfile
import unittest
from pathlib import Path

from nl2sql_eval.db.executor import SafeSQLExecutor, analyze_sql_safety
from nl2sql_eval.db.seed import build_test_suite_databases, ensure_snapshot_db
from nl2sql_eval.evaluators.correctness import evaluate_sql_correctness
from nl2sql_eval.sql_parser import normalize_sql, parse_sql


class TestCorrectnessAndParser(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = ensure_snapshot_db(Path(self.tmpdir.name) / "snap.db")
        self.suite_paths = build_test_suite_databases(Path(self.tmpdir.name) / "suites")
        self.executor = SafeSQLExecutor(self.db_path)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_normalization_and_structural_equivalence(self):
        ref = """
        -- Count customers
        SELECT segment, COUNT(customer_id) AS customer_count
        FROM customers
        GROUP BY segment
        ORDER BY customer_count DESC;
        """
        equivalent = (
            "select c.segment, count(c.customer_id) as cnt "
            "from customers c group by c.segment order by cnt desc"
        )
        self.assertEqual(
            normalize_sql("SELECT a FROM t; -- comment"),
            normalize_sql("select a from t"),
        )
        report = evaluate_sql_correctness(
            reference_sql=ref,
            generated_sql=equivalent,
            executor=self.executor,
            order_relevant=True,
            test_suite_db_paths=self.suite_paths,
        )
        self.assertTrue(report.syntax_valid)
        self.assertTrue(report.execution_accuracy)
        self.assertGreater(report.structural_similarity, 80.0)
        self.assertEqual(report.test_suite_accuracy, 100.0)
        self.assertTrue(report.test_suite_passed)

    def test_syntax_error_and_safety_guard(self):
        bad_syntax = "SELEC * FORM customers WHERE"
        r_bad = evaluate_sql_correctness(
            reference_sql="SELECT customer_id FROM customers;",
            generated_sql=bad_syntax,
            executor=self.executor,
        )
        self.assertFalse(r_bad.syntax_valid)
        self.assertFalse(r_bad.execution_succeeded)
        self.assertFalse(r_bad.execution_accuracy)

        unsafe = "DROP TABLE customers;"
        safety = analyze_sql_safety(unsafe)
        self.assertFalse(safety.is_safe)
        self.assertFalse(safety.is_read_only)
        self.assertLess(safety.score, 50.0)

        r_unsafe = evaluate_sql_correctness(
            reference_sql="SELECT customer_id FROM customers;",
            generated_sql=unsafe,
            executor=self.executor,
        )
        self.assertFalse(r_unsafe.execution_succeeded)

    def test_parser_clause_extraction(self):
        sql = (
            "SELECT c.customer_name, SUM(o.total_amount) AS spend "
            "FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.order_date >= '2025-01-01' AND o.order_date <= '2025-12-31' "
            "GROUP BY c.customer_name ORDER BY spend DESC LIMIT 3;"
        )
        parsed = parse_sql(sql)
        self.assertEqual(set(parsed.tables), {"customers", "orders"})
        self.assertEqual(parsed.limit, 3)
        self.assertEqual(parsed.joins[0]["join_type"], "LEFT")
        self.assertIn("SUM", parsed.aggregations)


if __name__ == "__main__":
    unittest.main()
