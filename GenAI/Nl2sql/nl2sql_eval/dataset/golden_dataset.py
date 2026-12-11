"""Golden evaluation dataset containing 42 NL2SQL benchmark cases."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from nl2sql_eval.db.executor import SafeSQLExecutor
from nl2sql_eval.db.seed import ensure_snapshot_db

DATASET_JSON_PATH = Path(__file__).resolve().parent / "golden_dataset.json"


@dataclass
class GoldenQuestion:
    """Complete annotation record for one NL2SQL evaluation test case."""

    question_id: str
    natural_language_question: str
    difficulty_level: str  # easy | medium | hard
    expected_intent: Dict[str, Any]
    required_tables: List[str]
    required_columns: List[str]
    required_joins: List[Dict[str, str]]
    expected_metrics: List[Dict[str, Any]]
    expected_filters: List[Dict[str, Any]]
    expected_group_by: List[str]
    expected_order_by: List[Dict[str, str]]
    expected_limit: int | None
    reference_sql: str
    expected_result: Dict[str, Any] = field(default_factory=dict)
    evaluation_category: str = "aggregation"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _j(left: str, right: str, on: str, join_type: str = "INNER") -> Dict[str, str]:
    return {"left_table": left, "right_table": right, "on": on, "join_type": join_type}


def _m(expr: str, agg: str | None = None, alias: str | None = None) -> Dict[str, Any]:
    return {"expression": expr, "aggregation": agg, "alias": alias}


def _f(column: str, op: str, value: Any, kind: str = "value") -> Dict[str, Any]:
    return {"column": column, "operator": op, "value": value, "kind": kind}


def _o(column: str, direction: str = "ASC") -> Dict[str, str]:
    return {"column": column, "direction": direction.upper()}


RAW_GOLDEN_QUESTIONS: List[Dict[str, Any]] = [
    # =========================================================
    # 1. AGGREGATION (6 cases: 3 easy, 2 medium, 1 hard)
    # =========================================================
    {
        "question_id": "Q001",
        "natural_language_question": "How many customers are in each customer segment?",
        "difficulty_level": "easy",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Count total customers grouped by customer segment, sorted from largest segment to smallest.",
            "grain": "customers.segment",
            "order_relevant": True,
        },
        "required_tables": ["customers"],
        "required_columns": ["customers.segment", "customers.customer_id"],
        "required_joins": [],
        "expected_metrics": [_m("COUNT(customer_id)", "COUNT", "customer_count")],
        "expected_filters": [],
        "expected_group_by": ["customers.segment"],
        "expected_order_by": [_o("customer_count", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT segment, COUNT(customer_id) AS customer_count "
            "FROM customers GROUP BY segment ORDER BY customer_count DESC;"
        ),
    },
    {
        "question_id": "Q002",
        "natural_language_question": "What is the total revenue and average order amount for completed orders?",
        "difficulty_level": "easy",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Compute sum and average of order total_amount restricted to completed orders.",
            "grain": "overall",
            "order_relevant": False,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.total_amount", "orders.status"],
        "required_joins": [],
        "expected_metrics": [
            _m("SUM(total_amount)", "SUM", "total_revenue"),
            _m("AVG(total_amount)", "AVG", "avg_order_amount"),
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": [],
        "expected_order_by": [],
        "expected_limit": None,
        "reference_sql": (
            "SELECT SUM(total_amount) AS total_revenue, AVG(total_amount) AS avg_order_amount "
            "FROM orders WHERE status = 'completed';"
        ),
    },
    {
        "question_id": "Q003",
        "natural_language_question": "Show the total payment amount grouped by payment method for paid payments.",
        "difficulty_level": "easy",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Sum successful (paid) payments by payment_method ordered descending by amount.",
            "grain": "payments.payment_method",
            "order_relevant": True,
        },
        "required_tables": ["payments"],
        "required_columns": ["payments.payment_method", "payments.amount", "payments.payment_status"],
        "required_joins": [],
        "expected_metrics": [_m("SUM(amount)", "SUM", "total_paid")],
        "expected_filters": [_f("payments.payment_status", "=", "paid")],
        "expected_group_by": ["payments.payment_method"],
        "expected_order_by": [_o("total_paid", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT payment_method, SUM(amount) AS total_paid "
            "FROM payments WHERE payment_status = 'paid' "
            "GROUP BY payment_method ORDER BY total_paid DESC;"
        ),
    },
    {
        "question_id": "Q004",
        "natural_language_question": "Which countries have more than 2 completed orders, and how many completed orders does each have?",
        "difficulty_level": "medium",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Count completed orders by shipping_country with HAVING COUNT > 2.",
            "grain": "orders.shipping_country",
            "order_relevant": True,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.shipping_country", "orders.order_id", "orders.status"],
        "required_joins": [],
        "expected_metrics": [_m("COUNT(order_id)", "COUNT", "completed_orders")],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("COUNT(order_id)", ">", 2, kind="having"),
        ],
        "expected_group_by": ["orders.shipping_country"],
        "expected_order_by": [_o("completed_orders", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT shipping_country, COUNT(order_id) AS completed_orders "
            "FROM orders WHERE status = 'completed' "
            "GROUP BY shipping_country HAVING COUNT(order_id) > 2 "
            "ORDER BY completed_orders DESC;"
        ),
    },
    {
        "question_id": "Q005",
        "natural_language_question": "What are the minimum, maximum, and average salaries across active departments?",
        "difficulty_level": "medium",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Calculate min, max, and average employee salary per department.",
            "grain": "departments.department_name",
            "order_relevant": True,
        },
        "required_tables": ["departments", "employees"],
        "required_columns": [
            "departments.department_name",
            "employees.salary",
            "employees.department_id",
            "departments.department_id",
        ],
        "required_joins": [_j("employees", "departments", "employees.department_id = departments.department_id")],
        "expected_metrics": [
            _m("MIN(employees.salary)", "MIN", "min_salary"),
            _m("MAX(employees.salary)", "MAX", "max_salary"),
            _m("AVG(employees.salary)", "AVG", "avg_salary"),
        ],
        "expected_filters": [],
        "expected_group_by": ["departments.department_name"],
        "expected_order_by": [_o("avg_salary", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT d.department_name, MIN(e.salary) AS min_salary, "
            "MAX(e.salary) AS max_salary, AVG(e.salary) AS avg_salary "
            "FROM employees e JOIN departments d ON e.department_id = d.department_id "
            "GROUP BY d.department_name ORDER BY avg_salary DESC;"
        ),
    },
    {
        "question_id": "Q006",
        "natural_language_question": "Calculate the gross profit margin percentage for each active product across completed order items.",
        "difficulty_level": "hard",
        "evaluation_category": "aggregation",
        "expected_intent": {
            "summary": "Join order_items, orders, products; filter completed orders and active products; compute revenue, cost, and margin pct.",
            "grain": "products.product_name",
            "order_relevant": True,
        },
        "required_tables": ["order_items", "orders", "products"],
        "required_columns": [
            "products.product_name",
            "products.is_active",
            "products.cost_price",
            "order_items.quantity",
            "order_items.unit_price",
            "orders.status",
        ],
        "required_joins": [
            _j("order_items", "orders", "order_items.order_id = orders.order_id"),
            _j("order_items", "products", "order_items.product_id = products.product_id"),
        ],
        "expected_metrics": [
            _m("SUM(order_items.quantity * order_items.unit_price)", "SUM", "gross_revenue"),
            _m("ROUND(100.0 * SUM((order_items.unit_price - products.cost_price) * order_items.quantity) / SUM(order_items.unit_price * order_items.quantity), 2)", "SUM", "gross_margin_pct"),
        ],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("products.is_active", "=", 1),
        ],
        "expected_group_by": ["products.product_name"],
        "expected_order_by": [_o("gross_margin_pct", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT p.product_name, "
            "SUM(oi.quantity * oi.unit_price) AS gross_revenue, "
            "ROUND(100.0 * SUM((oi.unit_price - p.cost_price) * oi.quantity) / "
            "SUM(oi.unit_price * oi.quantity), 2) AS gross_margin_pct "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "WHERE o.status = 'completed' AND p.is_active = 1 "
            "GROUP BY p.product_name ORDER BY gross_margin_pct DESC;"
        ),
    },
    # =========================================================
    # 2. JOINS (6 cases: 2 easy, 2 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q007",
        "natural_language_question": "List all active products along with their category name ordered by unit price descending.",
        "difficulty_level": "easy",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "Join products and categories for active products sorted by unit_price desc.",
            "grain": "products.product_id",
            "order_relevant": True,
        },
        "required_tables": ["products", "categories"],
        "required_columns": [
            "products.product_name",
            "categories.category_name",
            "products.unit_price",
            "products.is_active",
        ],
        "required_joins": [_j("products", "categories", "products.category_id = categories.category_id")],
        "expected_metrics": [],
        "expected_filters": [_f("products.is_active", "=", 1)],
        "expected_group_by": [],
        "expected_order_by": [_o("products.unit_price", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT p.product_name, c.category_name, p.unit_price "
            "FROM products p JOIN categories c ON p.category_id = c.category_id "
            "WHERE p.is_active = 1 ORDER BY p.unit_price DESC;"
        ),
    },
    {
        "question_id": "Q008",
        "natural_language_question": "Show each employee's full name, role, and department name for employees in the Sales department.",
        "difficulty_level": "easy",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "Join employees and departments filtering to Sales department.",
            "grain": "employees.employee_id",
            "order_relevant": True,
        },
        "required_tables": ["employees", "departments"],
        "required_columns": [
            "employees.full_name",
            "employees.role",
            "departments.department_name",
            "employees.department_id",
        ],
        "required_joins": [_j("employees", "departments", "employees.department_id = departments.department_id")],
        "expected_metrics": [],
        "expected_filters": [_f("departments.department_name", "=", "Sales")],
        "expected_group_by": [],
        "expected_order_by": [_o("employees.full_name", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT e.full_name, e.role, d.department_name "
            "FROM employees e JOIN departments d ON e.department_id = d.department_id "
            "WHERE d.department_name = 'Sales' ORDER BY e.full_name ASC;"
        ),
    },
    {
        "question_id": "Q009",
        "natural_language_question": "What is the total completed order revenue managed by each account manager?",
        "difficulty_level": "medium",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "Join orders -> customers -> employees (account_manager_id) to sum completed order revenue per account manager.",
            "grain": "employees.full_name",
            "order_relevant": True,
        },
        "required_tables": ["orders", "customers", "employees"],
        "required_columns": [
            "employees.full_name",
            "orders.total_amount",
            "orders.status",
            "customers.account_manager_id",
        ],
        "required_joins": [
            _j("orders", "customers", "orders.customer_id = customers.customer_id"),
            _j("customers", "employees", "customers.account_manager_id = employees.employee_id"),
        ],
        "expected_metrics": [_m("SUM(orders.total_amount)", "SUM", "managed_revenue")],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["employees.full_name"],
        "expected_order_by": [_o("managed_revenue", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT e.full_name AS account_manager, SUM(o.total_amount) AS managed_revenue "
            "FROM orders o "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "JOIN employees e ON c.account_manager_id = e.employee_id "
            "WHERE o.status = 'completed' "
            "GROUP BY e.full_name ORDER BY managed_revenue DESC;"
        ),
    },
    {
        "question_id": "Q010",
        "natural_language_question": "List all customers and their total number of completed orders, including customers with zero completed orders.",
        "difficulty_level": "medium",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "LEFT JOIN customers with completed orders so zero-order customers appear with 0.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.customer_id", "customers.customer_name", "orders.order_id", "orders.status"],
        "required_joins": [_j("customers", "orders", "customers.customer_id = orders.customer_id", "LEFT")],
        "expected_metrics": [_m("COUNT(orders.order_id)", "COUNT", "completed_order_count")],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["customers.customer_id", "customers.customer_name"],
        "expected_order_by": [_o("completed_order_count", "DESC"), _o("customers.customer_name", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT c.customer_name, COUNT(o.order_id) AS completed_order_count "
            "FROM customers c "
            "LEFT JOIN orders o ON c.customer_id = o.customer_id AND o.status = 'completed' "
            "GROUP BY c.customer_id, c.customer_name "
            "ORDER BY completed_order_count DESC, c.customer_name ASC;"
        ),
    },
    {
        "question_id": "Q011",
        "natural_language_question": "Show each employee alongside their manager's name, including executives who have no manager.",
        "difficulty_level": "hard",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "Self LEFT JOIN on employees to display employee and manager names.",
            "grain": "employees.employee_id",
            "order_relevant": True,
        },
        "required_tables": ["employees"],
        "required_columns": ["employees.full_name", "employees.role", "employees.manager_id", "employees.employee_id"],
        "required_joins": [_j("employees", "employees", "employees.manager_id = employees.employee_id", "LEFT")],
        "expected_metrics": [],
        "expected_filters": [],
        "expected_group_by": [],
        "expected_order_by": [_o("employees.employee_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT e.full_name AS employee_name, e.role, m.full_name AS manager_name "
            "FROM employees e LEFT JOIN employees m ON e.manager_id = m.employee_id "
            "ORDER BY e.employee_id ASC;"
        ),
    },
    {
        "question_id": "Q012",
        "natural_language_question": "Find total units sold and revenue per parent category name across completed orders.",
        "difficulty_level": "hard",
        "evaluation_category": "joins",
        "expected_intent": {
            "summary": "Roll up child categories into parent categories via COALESCE(parent, self) across completed order items.",
            "grain": "parent_category",
            "order_relevant": True,
        },
        "required_tables": ["order_items", "orders", "products", "categories"],
        "required_columns": [
            "categories.category_name",
            "categories.parent_category_id",
            "order_items.quantity",
            "order_items.unit_price",
            "orders.status",
        ],
        "required_joins": [
            _j("order_items", "orders", "order_items.order_id = orders.order_id"),
            _j("order_items", "products", "order_items.product_id = products.product_id"),
            _j("products", "categories", "products.category_id = categories.category_id"),
            _j("categories", "categories", "categories.parent_category_id = categories.category_id", "LEFT"),
        ],
        "expected_metrics": [
            _m("SUM(order_items.quantity)", "SUM", "units_sold"),
            _m("SUM(order_items.quantity * order_items.unit_price)", "SUM", "gross_revenue"),
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["parent_category"],
        "expected_order_by": [_o("gross_revenue", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT COALESCE(pc.category_name, c.category_name) AS parent_category, "
            "SUM(oi.quantity) AS units_sold, "
            "SUM(oi.quantity * oi.unit_price) AS gross_revenue "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "JOIN categories c ON p.category_id = c.category_id "
            "LEFT JOIN categories pc ON c.parent_category_id = pc.category_id "
            "WHERE o.status = 'completed' "
            "GROUP BY COALESCE(pc.category_name, c.category_name) "
            "ORDER BY gross_revenue DESC;"
        ),
    },
    # =========================================================
    # 3. DATE FILTERS (6 cases: 2 easy, 2 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q013",
        "natural_language_question": "List all orders placed in 2026 ordered by order date.",
        "difficulty_level": "easy",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Retrieve 2026 orders sorted chronologically.",
            "grain": "orders.order_id",
            "order_relevant": True,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.order_id", "orders.order_date", "orders.status", "orders.total_amount"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("orders.order_date", "BETWEEN", ["2026-01-01", "2026-12-31"], kind="date_range")],
        "expected_group_by": [],
        "expected_order_by": [_o("orders.order_date", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT order_id, order_date, status, total_amount "
            "FROM orders WHERE order_date >= '2026-01-01' AND order_date <= '2026-12-31' "
            "ORDER BY order_date ASC;"
        ),
    },
    {
        "question_id": "Q014",
        "natural_language_question": "How many customers signed up in 2025?",
        "difficulty_level": "easy",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Count customers with signup_date in calendar year 2025.",
            "grain": "overall",
            "order_relevant": False,
        },
        "required_tables": ["customers"],
        "required_columns": ["customers.customer_id", "customers.signup_date"],
        "required_joins": [],
        "expected_metrics": [_m("COUNT(customer_id)", "COUNT", "signups_2025")],
        "expected_filters": [_f("customers.signup_date", "BETWEEN", ["2025-01-01", "2025-12-31"], kind="date_range")],
        "expected_group_by": [],
        "expected_order_by": [],
        "expected_limit": None,
        "reference_sql": (
            "SELECT COUNT(customer_id) AS signups_2025 "
            "FROM customers WHERE signup_date >= '2025-01-01' AND signup_date <= '2025-12-31';"
        ),
    },
    {
        "question_id": "Q015",
        "natural_language_question": "Show monthly completed order revenue for the first half of 2026.",
        "difficulty_level": "medium",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Aggregate completed order total_amount by YYYY-MM from 2026-01-01 through 2026-06-30.",
            "grain": "month",
            "order_relevant": True,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.order_date", "orders.total_amount", "orders.status"],
        "required_joins": [],
        "expected_metrics": [_m("SUM(total_amount)", "SUM", "monthly_revenue")],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("orders.order_date", "BETWEEN", ["2026-01-01", "2026-06-30"], kind="date_range"),
        ],
        "expected_group_by": ["order_month"],
        "expected_order_by": [_o("order_month", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT strftime('%Y-%m', order_date) AS order_month, SUM(total_amount) AS monthly_revenue "
            "FROM orders WHERE status = 'completed' "
            "AND order_date >= '2026-01-01' AND order_date <= '2026-06-30' "
            "GROUP BY order_month ORDER BY order_month ASC;"
        ),
    },
    {
        "question_id": "Q016",
        "natural_language_question": "What was the total paid payment amount in Q4 2025 by payment method?",
        "difficulty_level": "medium",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Sum paid payments between 2025-10-01 and 2025-12-31 grouped by payment_method.",
            "grain": "payments.payment_method",
            "order_relevant": True,
        },
        "required_tables": ["payments"],
        "required_columns": ["payments.payment_method", "payments.amount", "payments.payment_date", "payments.payment_status"],
        "required_joins": [],
        "expected_metrics": [_m("SUM(amount)", "SUM", "q4_paid_amount")],
        "expected_filters": [
            _f("payments.payment_status", "=", "paid"),
            _f("payments.payment_date", "BETWEEN", ["2025-10-01", "2025-12-31"], kind="date_range"),
        ],
        "expected_group_by": ["payments.payment_method"],
        "expected_order_by": [_o("q4_paid_amount", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT payment_method, SUM(amount) AS q4_paid_amount "
            "FROM payments WHERE payment_status = 'paid' "
            "AND payment_date >= '2025-10-01' AND payment_date <= '2025-12-31' "
            "GROUP BY payment_method ORDER BY q4_paid_amount DESC;"
        ),
    },
    {
        "question_id": "Q017",
        "natural_language_question": "Compare 2025 vs 2026 completed revenue by customer segment.",
        "difficulty_level": "hard",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Pivot 2025 and 2026 completed order revenue per customer segment.",
            "grain": "customers.segment",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.segment", "orders.order_date", "orders.total_amount", "orders.status"],
        "required_joins": [_j("orders", "customers", "orders.customer_id = customers.customer_id")],
        "expected_metrics": [
            _m("SUM(CASE WHEN strftime('%Y', orders.order_date) = '2025' THEN orders.total_amount ELSE 0 END)", "SUM", "revenue_2025"),
            _m("SUM(CASE WHEN strftime('%Y', orders.order_date) = '2026' THEN orders.total_amount ELSE 0 END)", "SUM", "revenue_2026"),
        ],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("orders.order_date", "BETWEEN", ["2025-01-01", "2026-12-31"], kind="date_range"),
        ],
        "expected_group_by": ["customers.segment"],
        "expected_order_by": [_o("customers.segment", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT c.segment, "
            "SUM(CASE WHEN strftime('%Y', o.order_date) = '2025' THEN o.total_amount ELSE 0 END) AS revenue_2025, "
            "SUM(CASE WHEN strftime('%Y', o.order_date) = '2026' THEN o.total_amount ELSE 0 END) AS revenue_2026 "
            "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.status = 'completed' AND o.order_date >= '2025-01-01' AND o.order_date <= '2026-12-31' "
            "GROUP BY c.segment ORDER BY c.segment ASC;"
        ),
    },
    {
        "question_id": "Q018",
        "natural_language_question": "What is the average resolution time in hours for resolved support tickets created in 2025 versus 2026?",
        "difficulty_level": "hard",
        "evaluation_category": "date_filters",
        "expected_intent": {
            "summary": "Compute average resolution duration in hours using julianday difference grouped by creation year for resolved tickets.",
            "grain": "ticket_year",
            "order_relevant": True,
        },
        "required_tables": ["support_tickets"],
        "required_columns": ["support_tickets.created_at", "support_tickets.resolved_at", "support_tickets.status"],
        "required_joins": [],
        "expected_metrics": [
            _m("ROUND(AVG((julianday(resolved_at) - julianday(created_at)) * 24.0), 2)", "AVG", "avg_resolution_hours"),
        ],
        "expected_filters": [
            _f("support_tickets.resolved_at", "IS NOT NULL", None),
            _f("support_tickets.created_at", "BETWEEN", ["2025-01-01", "2026-12-31"], kind="date_range"),
        ],
        "expected_group_by": ["ticket_year"],
        "expected_order_by": [_o("ticket_year", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT strftime('%Y', created_at) AS ticket_year, "
            "ROUND(AVG((julianday(resolved_at) - julianday(created_at)) * 24.0), 2) AS avg_resolution_hours "
            "FROM support_tickets "
            "WHERE resolved_at IS NOT NULL "
            "AND created_at >= '2025-01-01' AND created_at <= '2026-12-31' "
            "GROUP BY ticket_year ORDER BY ticket_year ASC;"
        ),
    },
    # =========================================================
    # 4. SUBQUERIES (6 cases: 1 easy, 3 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q019",
        "natural_language_question": "Find all completed orders whose total amount is above the average completed order amount.",
        "difficulty_level": "easy",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Filter completed orders exceeding scalar subquery average of completed order total_amount.",
            "grain": "orders.order_id",
            "order_relevant": True,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.order_id", "orders.customer_id", "orders.total_amount", "orders.status"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("orders.total_amount", ">", "AVG(orders.total_amount)", kind="subquery"),
        ],
        "expected_group_by": [],
        "expected_order_by": [_o("orders.total_amount", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT order_id, customer_id, total_amount "
            "FROM orders WHERE status = 'completed' "
            "AND total_amount > (SELECT AVG(total_amount) FROM orders WHERE status = 'completed') "
            "ORDER BY total_amount DESC;"
        ),
    },
    {
        "question_id": "Q020",
        "natural_language_question": "Which customers have never placed any order?",
        "difficulty_level": "medium",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Identify customers with no matching row in orders via NOT EXISTS or NOT IN.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.customer_id", "customers.customer_name", "customers.country", "orders.customer_id"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("orders.customer_id", "NOT EXISTS", None, kind="subquery")],
        "expected_group_by": [],
        "expected_order_by": [_o("customers.customer_name", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT c.customer_id, c.customer_name, c.country "
            "FROM customers c "
            "WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id) "
            "ORDER BY c.customer_name ASC;"
        ),
    },
    {
        "question_id": "Q021",
        "natural_language_question": "List employees who earn more than the average salary of their own department.",
        "difficulty_level": "medium",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Correlated subquery comparing employee salary against their department average salary.",
            "grain": "employees.employee_id",
            "order_relevant": True,
        },
        "required_tables": ["employees", "departments"],
        "required_columns": ["employees.full_name", "employees.salary", "employees.department_id", "departments.department_name"],
        "required_joins": [_j("employees", "departments", "employees.department_id = departments.department_id")],
        "expected_metrics": [],
        "expected_filters": [_f("employees.salary", ">", "AVG(department salary)", kind="subquery")],
        "expected_group_by": [],
        "expected_order_by": [_o("employees.salary", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT e.full_name, d.department_name, e.salary "
            "FROM employees e JOIN departments d ON e.department_id = d.department_id "
            "WHERE e.salary > (SELECT AVG(e2.salary) FROM employees e2 WHERE e2.department_id = e.department_id) "
            "ORDER BY e.salary DESC;"
        ),
    },
    {
        "question_id": "Q022",
        "natural_language_question": "Find products that have never been ordered in any completed order.",
        "difficulty_level": "medium",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Select products not appearing in order_items joined to completed orders.",
            "grain": "products.product_id",
            "order_relevant": True,
        },
        "required_tables": ["products", "order_items", "orders"],
        "required_columns": ["products.product_id", "products.product_name", "order_items.product_id", "orders.status"],
        "required_joins": [_j("order_items", "orders", "order_items.order_id = orders.order_id")],
        "expected_metrics": [],
        "expected_filters": [_f("products.product_id", "NOT IN", "completed order products", kind="subquery")],
        "expected_group_by": [],
        "expected_order_by": [_o("products.product_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT p.product_id, p.product_name "
            "FROM products p "
            "WHERE p.product_id NOT IN ("
            "SELECT oi.product_id FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "WHERE o.status = 'completed'"
            ") ORDER BY p.product_id ASC;"
        ),
    },
    {
        "question_id": "Q023",
        "natural_language_question": "Find customers whose total completed spend exceeds the average customer completed spend.",
        "difficulty_level": "hard",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Use CTE/subquery of per-customer completed spend and filter customers above the average customer total spend.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.customer_id", "customers.customer_name", "orders.total_amount", "orders.status"],
        "required_joins": [_j("customers", "orders", "customers.customer_id = orders.customer_id")],
        "expected_metrics": [_m("SUM(orders.total_amount)", "SUM", "customer_spend")],
        "expected_filters": [
            _f("orders.status", "=", "completed"),
            _f("customer_spend", ">", "AVG(customer_spend)", kind="subquery"),
        ],
        "expected_group_by": ["customers.customer_id", "customers.customer_name"],
        "expected_order_by": [_o("customer_spend", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "WITH customer_totals AS ("
            "SELECT c.customer_id, c.customer_name, SUM(o.total_amount) AS customer_spend "
            "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.status = 'completed' GROUP BY c.customer_id, c.customer_name"
            ") "
            "SELECT customer_id, customer_name, customer_spend "
            "FROM customer_totals "
            "WHERE customer_spend > (SELECT AVG(customer_spend) FROM customer_totals) "
            "ORDER BY customer_spend DESC;"
        ),
    },
    {
        "question_id": "Q024",
        "natural_language_question": "Which customers have both at least one completed order and at least one open or escalated support ticket?",
        "difficulty_level": "hard",
        "evaluation_category": "subqueries",
        "expected_intent": {
            "summary": "Intersect customers having completed orders with customers having open/escalated/in_progress tickets.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders", "support_tickets"],
        "required_columns": [
            "customers.customer_id",
            "customers.customer_name",
            "orders.status",
            "support_tickets.status",
        ],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [
            _f("orders.status", "=", "completed", kind="subquery"),
            _f("support_tickets.status", "IN", ["open", "escalated", "in_progress"], kind="subquery"),
        ],
        "expected_group_by": [],
        "expected_order_by": [_o("customers.customer_name", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT c.customer_id, c.customer_name "
            "FROM customers c "
            "WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id = c.customer_id AND o.status = 'completed') "
            "AND EXISTS (SELECT 1 FROM support_tickets st WHERE st.customer_id = c.customer_id AND st.status IN ('open', 'escalated', 'in_progress')) "
            "ORDER BY c.customer_name ASC;"
        ),
    },
    # =========================================================
    # 5. RANKING (6 cases: 2 easy, 2 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q025",
        "natural_language_question": "What are the top 5 highest-revenue completed orders?",
        "difficulty_level": "easy",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Return top 5 completed orders sorted by total_amount descending.",
            "grain": "orders.order_id",
            "order_relevant": True,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.order_id", "orders.customer_id", "orders.total_amount", "orders.status"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": [],
        "expected_order_by": [_o("orders.total_amount", "DESC")],
        "expected_limit": 5,
        "reference_sql": (
            "SELECT order_id, customer_id, total_amount "
            "FROM orders WHERE status = 'completed' "
            "ORDER BY total_amount DESC LIMIT 5;"
        ),
    },
    {
        "question_id": "Q026",
        "natural_language_question": "List the top 3 customers by total completed spending.",
        "difficulty_level": "easy",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Join customers and completed orders, sum total_amount, return top 3 descending.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.customer_name", "orders.total_amount", "orders.status"],
        "required_joins": [_j("customers", "orders", "customers.customer_id = orders.customer_id")],
        "expected_metrics": [_m("SUM(orders.total_amount)", "SUM", "total_spent")],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["customers.customer_id", "customers.customer_name"],
        "expected_order_by": [_o("total_spent", "DESC")],
        "expected_limit": 3,
        "reference_sql": (
            "SELECT c.customer_name, SUM(o.total_amount) AS total_spent "
            "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.status = 'completed' "
            "GROUP BY c.customer_id, c.customer_name "
            "ORDER BY total_spent DESC LIMIT 3;"
        ),
    },
    {
        "question_id": "Q027",
        "natural_language_question": "Which top 3 products generated the highest gross revenue across completed orders?",
        "difficulty_level": "medium",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Sum quantity * unit_price across completed orders per product and limit to top 3.",
            "grain": "products.product_name",
            "order_relevant": True,
        },
        "required_tables": ["products", "order_items", "orders"],
        "required_columns": ["products.product_name", "order_items.quantity", "order_items.unit_price", "orders.status"],
        "required_joins": [
            _j("order_items", "products", "order_items.product_id = products.product_id"),
            _j("order_items", "orders", "order_items.order_id = orders.order_id"),
        ],
        "expected_metrics": [_m("SUM(order_items.quantity * order_items.unit_price)", "SUM", "product_revenue")],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["products.product_id", "products.product_name"],
        "expected_order_by": [_o("product_revenue", "DESC")],
        "expected_limit": 3,
        "reference_sql": (
            "SELECT p.product_name, SUM(oi.quantity * oi.unit_price) AS product_revenue "
            "FROM order_items oi "
            "JOIN products p ON oi.product_id = p.product_id "
            "JOIN orders o ON oi.order_id = o.order_id "
            "WHERE o.status = 'completed' "
            "GROUP BY p.product_id, p.product_name "
            "ORDER BY product_revenue DESC LIMIT 3;"
        ),
    },
    {
        "question_id": "Q028",
        "natural_language_question": "Rank all employees by salary within each department.",
        "difficulty_level": "medium",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Apply DENSE_RANK() OVER (PARTITION BY department_id ORDER BY salary DESC) across employees.",
            "grain": "employees.employee_id",
            "order_relevant": True,
        },
        "required_tables": ["employees", "departments"],
        "required_columns": ["employees.full_name", "employees.salary", "departments.department_name"],
        "required_joins": [_j("employees", "departments", "employees.department_id = departments.department_id")],
        "expected_metrics": [_m("DENSE_RANK() OVER (PARTITION BY d.department_id ORDER BY e.salary DESC)", "WINDOW", "dept_salary_rank")],
        "expected_filters": [],
        "expected_group_by": [],
        "expected_order_by": [_o("departments.department_name", "ASC"), _o("dept_salary_rank", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT d.department_name, e.full_name, e.salary, "
            "DENSE_RANK() OVER (PARTITION BY d.department_id ORDER BY e.salary DESC) AS dept_salary_rank "
            "FROM employees e JOIN departments d ON e.department_id = d.department_id "
            "ORDER BY d.department_name ASC, dept_salary_rank ASC;"
        ),
    },
    {
        "question_id": "Q029",
        "natural_language_question": "Find the top spending customer in each country based on completed orders.",
        "difficulty_level": "hard",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Rank customers per country by completed spend using ROW_NUMBER() and return rank = 1.",
            "grain": "customers.country",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders"],
        "required_columns": ["customers.country", "customers.customer_name", "orders.total_amount", "orders.status"],
        "required_joins": [_j("customers", "orders", "customers.customer_id = orders.customer_id")],
        "expected_metrics": [_m("SUM(orders.total_amount)", "SUM", "total_spent")],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["customers.country", "customers.customer_id", "customers.customer_name"],
        "expected_order_by": [_o("total_spent", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "WITH ranked_customers AS ("
            "SELECT c.country, c.customer_name, SUM(o.total_amount) AS total_spent, "
            "ROW_NUMBER() OVER (PARTITION BY c.country ORDER BY SUM(o.total_amount) DESC, c.customer_name ASC) AS rn "
            "FROM customers c JOIN orders o ON c.customer_id = o.customer_id "
            "WHERE o.status = 'completed' "
            "GROUP BY c.country, c.customer_id, c.customer_name"
            ") "
            "SELECT country, customer_name, total_spent "
            "FROM ranked_customers WHERE rn = 1 ORDER BY total_spent DESC;"
        ),
    },
    {
        "question_id": "Q030",
        "natural_language_question": "Who is the second highest paid employee in the entire company?",
        "difficulty_level": "hard",
        "evaluation_category": "ranking",
        "expected_intent": {
            "summary": "Order employees by salary descending using DENSE_RANK = 2 (or OFFSET 1 LIMIT 1).",
            "grain": "employees.employee_id",
            "order_relevant": True,
        },
        "required_tables": ["employees"],
        "required_columns": ["employees.full_name", "employees.role", "employees.salary"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("salary_rank", "=", 2, kind="window_filter")],
        "expected_group_by": [],
        "expected_order_by": [_o("employees.salary", "DESC")],
        "expected_limit": 1,
        "reference_sql": (
            "WITH ranked_emp AS ("
            "SELECT full_name, role, salary, DENSE_RANK() OVER (ORDER BY salary DESC) AS rnk "
            "FROM employees"
            ") "
            "SELECT full_name, role, salary FROM ranked_emp WHERE rnk = 2 LIMIT 1;"
        ),
    },
    # =========================================================
    # 6. NULL HANDLING (6 cases: 2 easy, 2 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q031",
        "natural_language_question": "List all support tickets that have not been resolved yet.",
        "difficulty_level": "easy",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "Select support tickets where resolved_at IS NULL.",
            "grain": "support_tickets.ticket_id",
            "order_relevant": True,
        },
        "required_tables": ["support_tickets"],
        "required_columns": ["support_tickets.ticket_id", "support_tickets.priority", "support_tickets.status", "support_tickets.resolved_at"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("support_tickets.resolved_at", "IS NULL", None)],
        "expected_group_by": [],
        "expected_order_by": [_o("support_tickets.ticket_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT ticket_id, customer_id, priority, status, created_at "
            "FROM support_tickets WHERE resolved_at IS NULL ORDER BY ticket_id ASC;"
        ),
    },
    {
        "question_id": "Q032",
        "natural_language_question": "Show all customers who do not have an assigned account manager.",
        "difficulty_level": "easy",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "Find customers where account_manager_id IS NULL.",
            "grain": "customers.customer_id",
            "order_relevant": True,
        },
        "required_tables": ["customers"],
        "required_columns": ["customers.customer_id", "customers.customer_name", "customers.segment", "customers.account_manager_id"],
        "required_joins": [],
        "expected_metrics": [],
        "expected_filters": [_f("customers.account_manager_id", "IS NULL", None)],
        "expected_group_by": [],
        "expected_order_by": [_o("customers.customer_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT customer_id, customer_name, segment, country "
            "FROM customers WHERE account_manager_id IS NULL ORDER BY customer_id ASC;"
        ),
    },
    {
        "question_id": "Q033",
        "natural_language_question": "What is the total discount given across completed orders, treating missing discounts as zero?",
        "difficulty_level": "medium",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "Use COALESCE(discount_amount, 0) to sum and average discounts safely over completed orders.",
            "grain": "overall",
            "order_relevant": False,
        },
        "required_tables": ["orders"],
        "required_columns": ["orders.discount_amount", "orders.status"],
        "required_joins": [],
        "expected_metrics": [
            _m("SUM(COALESCE(discount_amount, 0))", "SUM", "total_discount"),
            _m("AVG(COALESCE(discount_amount, 0))", "AVG", "avg_discount"),
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": [],
        "expected_order_by": [],
        "expected_limit": None,
        "reference_sql": (
            "SELECT SUM(COALESCE(discount_amount, 0)) AS total_discount, "
            "AVG(COALESCE(discount_amount, 0)) AS avg_discount "
            "FROM orders WHERE status = 'completed';"
        ),
    },
    {
        "question_id": "Q034",
        "natural_language_question": "List all support tickets with the assigned employee name, showing 'Unassigned' when no employee is assigned.",
        "difficulty_level": "medium",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "LEFT JOIN support_tickets to employees and use COALESCE(employees.full_name, 'Unassigned').",
            "grain": "support_tickets.ticket_id",
            "order_relevant": True,
        },
        "required_tables": ["support_tickets", "employees"],
        "required_columns": ["support_tickets.ticket_id", "support_tickets.priority", "support_tickets.status", "employees.full_name"],
        "required_joins": [_j("support_tickets", "employees", "support_tickets.assigned_employee_id = employees.employee_id", "LEFT")],
        "expected_metrics": [],
        "expected_filters": [],
        "expected_group_by": [],
        "expected_order_by": [_o("support_tickets.ticket_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT st.ticket_id, st.priority, st.status, "
            "COALESCE(e.full_name, 'Unassigned') AS assigned_agent "
            "FROM support_tickets st "
            "LEFT JOIN employees e ON st.assigned_employee_id = e.employee_id "
            "ORDER BY st.ticket_id ASC;"
        ),
    },
    {
        "question_id": "Q035",
        "natural_language_question": "Count total tickets, resolved tickets, and average satisfaction score (only where rated) per ticket priority.",
        "difficulty_level": "hard",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "Group support_tickets by priority counting non-null resolved_at and averaging non-null satisfaction_score.",
            "grain": "support_tickets.priority",
            "order_relevant": True,
        },
        "required_tables": ["support_tickets"],
        "required_columns": ["support_tickets.priority", "support_tickets.ticket_id", "support_tickets.resolved_at", "support_tickets.satisfaction_score"],
        "required_joins": [],
        "expected_metrics": [
            _m("COUNT(ticket_id)", "COUNT", "total_tickets"),
            _m("COUNT(resolved_at)", "COUNT", "resolved_tickets"),
            _m("ROUND(AVG(satisfaction_score), 2)", "AVG", "avg_csat"),
        ],
        "expected_filters": [],
        "expected_group_by": ["support_tickets.priority"],
        "expected_order_by": [_o("total_tickets", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT priority, COUNT(ticket_id) AS total_tickets, "
            "COUNT(resolved_at) AS resolved_tickets, "
            "ROUND(AVG(satisfaction_score), 2) AS avg_csat "
            "FROM support_tickets GROUP BY priority ORDER BY total_tickets DESC;"
        ),
    },
    {
        "question_id": "Q036",
        "natural_language_question": "Compute net line-item revenue per order for completed orders taking nullable discount_rate into account.",
        "difficulty_level": "hard",
        "evaluation_category": "null_handling",
        "expected_intent": {
            "summary": "Compute SUM(quantity * unit_price * (1 - COALESCE(discount_rate, 0))) per completed order.",
            "grain": "orders.order_id",
            "order_relevant": True,
        },
        "required_tables": ["orders", "order_items"],
        "required_columns": ["orders.order_id", "orders.status", "order_items.quantity", "order_items.unit_price", "order_items.discount_rate"],
        "required_joins": [_j("orders", "order_items", "orders.order_id = order_items.order_id")],
        "expected_metrics": [
            _m("ROUND(SUM(oi.quantity * oi.unit_price * (1.0 - COALESCE(oi.discount_rate, 0.0))), 2)", "SUM", "net_item_revenue")
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["orders.order_id"],
        "expected_order_by": [_o("net_item_revenue", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT o.order_id, "
            "ROUND(SUM(oi.quantity * oi.unit_price * (1.0 - COALESCE(oi.discount_rate, 0.0))), 2) AS net_item_revenue "
            "FROM orders o JOIN order_items oi ON o.order_id = oi.order_id "
            "WHERE o.status = 'completed' "
            "GROUP BY o.order_id ORDER BY net_item_revenue DESC;"
        ),
    },
    # =========================================================
    # 7. MULTI-TABLE ANALYTICS (6 cases: 1 easy, 3 medium, 2 hard)
    # =========================================================
    {
        "question_id": "Q037",
        "natural_language_question": "Show total completed revenue and number of orders by product category.",
        "difficulty_level": "easy",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Join categories -> products -> order_items -> orders for completed orders and aggregate revenue and distinct orders.",
            "grain": "categories.category_name",
            "order_relevant": True,
        },
        "required_tables": ["categories", "products", "order_items", "orders"],
        "required_columns": [
            "categories.category_name",
            "order_items.quantity",
            "order_items.unit_price",
            "orders.order_id",
            "orders.status",
        ],
        "required_joins": [
            _j("order_items", "orders", "order_items.order_id = orders.order_id"),
            _j("order_items", "products", "order_items.product_id = products.product_id"),
            _j("products", "categories", "products.category_id = categories.category_id"),
        ],
        "expected_metrics": [
            _m("COUNT(DISTINCT orders.order_id)", "COUNT", "order_count"),
            _m("SUM(order_items.quantity * order_items.unit_price)", "SUM", "category_revenue"),
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["categories.category_name"],
        "expected_order_by": [_o("category_revenue", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT c.category_name, COUNT(DISTINCT o.order_id) AS order_count, "
            "SUM(oi.quantity * oi.unit_price) AS category_revenue "
            "FROM order_items oi "
            "JOIN orders o ON oi.order_id = o.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "JOIN categories c ON p.category_id = c.category_id "
            "WHERE o.status = 'completed' "
            "GROUP BY c.category_name ORDER BY category_revenue DESC;"
        ),
    },
    {
        "question_id": "Q038",
        "natural_language_question": "For each customer segment, show total customers, completed orders, total completed revenue, and total support tickets.",
        "difficulty_level": "medium",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Combine customer counts, completed order metrics, and ticket counts per segment without fan-out duplication.",
            "grain": "customers.segment",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders", "support_tickets"],
        "required_columns": ["customers.segment", "customers.customer_id", "orders.total_amount", "orders.status", "support_tickets.ticket_id"],
        "required_joins": [
            _j("customers", "orders", "customers.customer_id = orders.customer_id", "LEFT"),
            _j("customers", "support_tickets", "customers.customer_id = support_tickets.customer_id", "LEFT"),
        ],
        "expected_metrics": [
            _m("COUNT(DISTINCT customers.customer_id)", "COUNT", "customer_count"),
            _m("SUM(orders.total_amount)", "SUM", "completed_revenue"),
            _m("COUNT(DISTINCT support_tickets.ticket_id)", "COUNT", "ticket_count"),
        ],
        "expected_filters": [_f("orders.status", "=", "completed")],
        "expected_group_by": ["customers.segment"],
        "expected_order_by": [_o("completed_revenue", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "WITH seg_orders AS ("
            "SELECT c.segment, COUNT(DISTINCT o.order_id) AS completed_orders, "
            "COALESCE(SUM(o.total_amount), 0) AS completed_revenue "
            "FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id AND o.status = 'completed' "
            "GROUP BY c.segment"
            "), seg_tickets AS ("
            "SELECT c.segment, COUNT(st.ticket_id) AS ticket_count "
            "FROM customers c LEFT JOIN support_tickets st ON c.customer_id = st.customer_id "
            "GROUP BY c.segment"
            "), seg_cust AS ("
            "SELECT segment, COUNT(customer_id) AS customer_count FROM customers GROUP BY segment"
            ") "
            "SELECT sc.segment, sc.customer_count, so.completed_orders, so.completed_revenue, st.ticket_count "
            "FROM seg_cust sc "
            "JOIN seg_orders so ON sc.segment = so.segment "
            "JOIN seg_tickets st ON sc.segment = st.segment "
            "ORDER BY so.completed_revenue DESC;"
        ),
    },
    {
        "question_id": "Q039",
        "natural_language_question": "List orders whose total amount does not match the sum of their paid payments, along with customer name.",
        "difficulty_level": "medium",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Reconcile orders against paid payments by LEFT JOIN and HAVING/WHERE mismatch.",
            "grain": "orders.order_id",
            "order_relevant": True,
        },
        "required_tables": ["orders", "payments", "customers"],
        "required_columns": ["orders.order_id", "customers.customer_name", "orders.total_amount", "payments.amount", "payments.payment_status"],
        "required_joins": [
            _j("orders", "customers", "orders.customer_id = customers.customer_id"),
            _j("orders", "payments", "orders.order_id = payments.order_id", "LEFT"),
        ],
        "expected_metrics": [_m("COALESCE(SUM(payments.amount), 0)", "SUM", "paid_amount")],
        "expected_filters": [_f("payments.payment_status", "=", "paid")],
        "expected_group_by": ["orders.order_id", "customers.customer_name", "orders.total_amount"],
        "expected_order_by": [_o("orders.order_id", "ASC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT o.order_id, c.customer_name, o.total_amount, "
            "COALESCE(SUM(CASE WHEN p.payment_status = 'paid' THEN p.amount ELSE 0 END), 0) AS paid_amount "
            "FROM orders o "
            "JOIN customers c ON o.customer_id = c.customer_id "
            "LEFT JOIN payments p ON o.order_id = p.order_id "
            "GROUP BY o.order_id, c.customer_name, o.total_amount "
            "HAVING ABS(o.total_amount - COALESCE(SUM(CASE WHEN p.payment_status = 'paid' THEN p.amount ELSE 0 END), 0)) > 0.01 "
            "ORDER BY o.order_id ASC;"
        ),
    },
    {
        "question_id": "Q040",
        "natural_language_question": "For each department, show employee headcount, total salary payroll, and percentage of annual budget spent on salaries.",
        "difficulty_level": "medium",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Join departments and employees to calculate headcount, payroll sum, and payroll/annual_budget percentage.",
            "grain": "departments.department_name",
            "order_relevant": True,
        },
        "required_tables": ["departments", "employees"],
        "required_columns": ["departments.department_name", "departments.annual_budget", "employees.employee_id", "employees.salary"],
        "required_joins": [_j("departments", "employees", "departments.department_id = employees.department_id", "LEFT")],
        "expected_metrics": [
            _m("COUNT(employees.employee_id)", "COUNT", "headcount"),
            _m("SUM(employees.salary)", "SUM", "total_payroll"),
            _m("ROUND(100.0 * SUM(employees.salary) / departments.annual_budget, 2)", "SUM", "budget_utilization_pct"),
        ],
        "expected_filters": [],
        "expected_group_by": ["departments.department_id", "departments.department_name", "departments.annual_budget"],
        "expected_order_by": [_o("budget_utilization_pct", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "SELECT d.department_name, COUNT(e.employee_id) AS headcount, "
            "COALESCE(SUM(e.salary), 0) AS total_payroll, "
            "ROUND(100.0 * COALESCE(SUM(e.salary), 0) / d.annual_budget, 2) AS budget_utilization_pct "
            "FROM departments d LEFT JOIN employees e ON d.department_id = e.department_id "
            "GROUP BY d.department_id, d.department_name, d.annual_budget "
            "ORDER BY budget_utilization_pct DESC;"
        ),
    },
    {
        "question_id": "Q041",
        "natural_language_question": "Identify the top 3 Enterprise customers by completed profit generated across all their purchased items.",
        "difficulty_level": "hard",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Join customers, orders, order_items, products; filter Enterprise segment and completed orders; compute profit and limit 3.",
            "grain": "customers.customer_name",
            "order_relevant": True,
        },
        "required_tables": ["customers", "orders", "order_items", "products"],
        "required_columns": [
            "customers.customer_name",
            "customers.segment",
            "orders.status",
            "order_items.quantity",
            "order_items.unit_price",
            "products.cost_price",
        ],
        "required_joins": [
            _j("customers", "orders", "customers.customer_id = orders.customer_id"),
            _j("orders", "order_items", "orders.order_id = order_items.order_id"),
            _j("order_items", "products", "order_items.product_id = products.product_id"),
        ],
        "expected_metrics": [
            _m("SUM((order_items.unit_price - products.cost_price) * order_items.quantity)", "SUM", "total_profit")
        ],
        "expected_filters": [
            _f("customers.segment", "=", "Enterprise"),
            _f("orders.status", "=", "completed"),
        ],
        "expected_group_by": ["customers.customer_id", "customers.customer_name"],
        "expected_order_by": [_o("total_profit", "DESC")],
        "expected_limit": 3,
        "reference_sql": (
            "SELECT c.customer_name, "
            "SUM((oi.unit_price - p.cost_price) * oi.quantity) AS total_profit "
            "FROM customers c "
            "JOIN orders o ON c.customer_id = o.customer_id "
            "JOIN order_items oi ON o.order_id = oi.order_id "
            "JOIN products p ON oi.product_id = p.product_id "
            "WHERE c.segment = 'Enterprise' AND o.status = 'completed' "
            "GROUP BY c.customer_id, c.customer_name "
            "ORDER BY total_profit DESC LIMIT 3;"
        ),
    },
    {
        "question_id": "Q042",
        "natural_language_question": "Show each support agent's resolved ticket count, average CSAT score, and the total completed revenue of customers they supported.",
        "difficulty_level": "hard",
        "evaluation_category": "multi_table_analytics",
        "expected_intent": {
            "summary": "Aggregate support agent ticket resolution metrics and distinct supported-customer completed revenue cleanly using CTEs.",
            "grain": "employees.full_name",
            "order_relevant": True,
        },
        "required_tables": ["employees", "support_tickets", "customers", "orders"],
        "required_columns": [
            "employees.full_name",
            "support_tickets.assigned_employee_id",
            "support_tickets.resolved_at",
            "support_tickets.satisfaction_score",
            "orders.total_amount",
            "orders.status",
        ],
        "required_joins": [
            _j("support_tickets", "employees", "support_tickets.assigned_employee_id = employees.employee_id"),
            _j("support_tickets", "customers", "support_tickets.customer_id = customers.customer_id"),
            _j("customers", "orders", "customers.customer_id = orders.customer_id"),
        ],
        "expected_metrics": [
            _m("COUNT(support_tickets.ticket_id)", "COUNT", "resolved_tickets"),
            _m("ROUND(AVG(support_tickets.satisfaction_score), 2)", "AVG", "avg_csat"),
            _m("SUM(orders.total_amount)", "SUM", "supported_customer_revenue"),
        ],
        "expected_filters": [
            _f("support_tickets.resolved_at", "IS NOT NULL", None),
            _f("orders.status", "=", "completed"),
        ],
        "expected_group_by": ["employees.employee_id", "employees.full_name"],
        "expected_order_by": [_o("resolved_tickets", "DESC"), _o("avg_csat", "DESC")],
        "expected_limit": None,
        "reference_sql": (
            "WITH agent_tickets AS ("
            "SELECT e.employee_id, e.full_name, COUNT(st.ticket_id) AS resolved_tickets, "
            "ROUND(AVG(st.satisfaction_score), 2) AS avg_csat "
            "FROM employees e JOIN support_tickets st ON e.employee_id = st.assigned_employee_id "
            "WHERE st.resolved_at IS NOT NULL "
            "GROUP BY e.employee_id, e.full_name"
            "), agent_cust_rev AS ("
            "SELECT DISTINCT st.assigned_employee_id AS employee_id, o.order_id, o.total_amount "
            "FROM support_tickets st "
            "JOIN orders o ON st.customer_id = o.customer_id "
            "WHERE st.resolved_at IS NOT NULL AND o.status = 'completed'"
            ") "
            "SELECT at.full_name, at.resolved_tickets, at.avg_csat, "
            "COALESCE(SUM(acr.total_amount), 0) AS supported_customer_revenue "
            "FROM agent_tickets at "
            "LEFT JOIN agent_cust_rev acr ON at.employee_id = acr.employee_id "
            "GROUP BY at.employee_id, at.full_name, at.resolved_tickets, at.avg_csat "
            "ORDER BY at.resolved_tickets DESC, at.avg_csat DESC;"
        ),
    },
]


def load_golden_dataset(
    db_path: Path | None = None, populate_results: bool = True
) -> List[GoldenQuestion]:
    """Load the 42 golden evaluation questions and optionally populate expected_result from DB."""
    executor = SafeSQLExecutor(ensure_snapshot_db(db_path)) if populate_results else None
    questions: List[GoldenQuestion] = []

    for item in RAW_GOLDEN_QUESTIONS:
        expected_result: Dict[str, Any] = {}
        if executor is not None:
            res = executor.execute(item["reference_sql"])
            if not res.success:
                raise RuntimeError(
                    f"Reference SQL failed for {item['question_id']}: {res.error}"
                )
            expected_result = {
                "columns": res.columns,
                "rows": [list(r) for r in res.rows],
                "row_count": res.row_count,
            }
        questions.append(
            GoldenQuestion(
                question_id=item["question_id"],
                natural_language_question=item["natural_language_question"],
                difficulty_level=item["difficulty_level"],
                expected_intent=item["expected_intent"],
                required_tables=list(item["required_tables"]),
                required_columns=list(item["required_columns"]),
                required_joins=list(item["required_joins"]),
                expected_metrics=list(item["expected_metrics"]),
                expected_filters=list(item["expected_filters"]),
                expected_group_by=list(item["expected_group_by"]),
                expected_order_by=list(item["expected_order_by"]),
                expected_limit=item["expected_limit"],
                reference_sql=item["reference_sql"],
                expected_result=expected_result,
                evaluation_category=item["evaluation_category"],
            )
        )
    return questions


def export_golden_dataset_json(output_path: Path | None = None) -> Path:
    """Persist the golden dataset with verified expected_result to JSON."""
    target = output_path or DATASET_JSON_PATH
    questions = load_golden_dataset(populate_results=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as fh:
        json.dump([q.to_dict() for q in questions], fh, indent=2)
    return target
