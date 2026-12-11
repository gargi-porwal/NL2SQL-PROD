"""Canonical enterprise analytics database schema and metadata."""

from __future__ import annotations

from typing import Dict, List, Tuple

SCHEMA_DDL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS departments (
    department_id INTEGER PRIMARY KEY,
    department_name TEXT NOT NULL UNIQUE,
    location TEXT NOT NULL,
    annual_budget REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS employees (
    employee_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    department_id INTEGER NOT NULL,
    role TEXT NOT NULL,
    hire_date TEXT NOT NULL,
    salary REAL NOT NULL,
    manager_id INTEGER NULL,
    FOREIGN KEY (department_id) REFERENCES departments(department_id),
    FOREIGN KEY (manager_id) REFERENCES employees(employee_id)
);

CREATE TABLE IF NOT EXISTS categories (
    category_id INTEGER PRIMARY KEY,
    category_name TEXT NOT NULL UNIQUE,
    parent_category_id INTEGER NULL,
    description TEXT NOT NULL,
    FOREIGN KEY (parent_category_id) REFERENCES categories(category_id)
);

CREATE TABLE IF NOT EXISTS products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    category_id INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    cost_price REAL NOT NULL,
    stock_quantity INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (category_id) REFERENCES categories(category_id)
);

CREATE TABLE IF NOT EXISTS customers (
    customer_id INTEGER PRIMARY KEY,
    customer_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    segment TEXT NOT NULL,
    country TEXT NOT NULL,
    signup_date TEXT NOT NULL,
    account_manager_id INTEGER NULL,
    FOREIGN KEY (account_manager_id) REFERENCES employees(employee_id)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    status TEXT NOT NULL,
    total_amount REAL NOT NULL,
    discount_amount REAL NULL,
    shipping_country TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    product_id INTEGER NOT NULL,
    quantity INTEGER NOT NULL,
    unit_price REAL NOT NULL,
    discount_rate REAL NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id)
);

CREATE TABLE IF NOT EXISTS payments (
    payment_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL,
    payment_date TEXT NOT NULL,
    payment_method TEXT NOT NULL,
    amount REAL NOT NULL,
    payment_status TEXT NOT NULL,
    FOREIGN KEY (order_id) REFERENCES orders(order_id)
);

CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL,
    assigned_employee_id INTEGER NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT NULL,
    priority TEXT NOT NULL,
    status TEXT NOT NULL,
    satisfaction_score REAL NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
    FOREIGN KEY (assigned_employee_id) REFERENCES employees(employee_id)
);
"""

# Rich metadata for schema retrieval (BM25, Vector, RRF, Reranker) and join-path validation.
SCHEMA_METADATA: Dict[str, dict] = {
    "departments": {
        "description": "Company organizational departments with office location and annual operating budget.",
        "synonyms": ["dept", "division", "team", "org unit", "budget"],
        "columns": {
            "department_id": "Unique identifier for each department (primary key).",
            "department_name": "Name of the department such as Engineering, Sales, Support, Finance.",
            "location": "City or office location where the department is headquartered.",
            "annual_budget": "Yearly allocated budget in USD for the department.",
        },
        "foreign_keys": [],
    },
    "employees": {
        "description": "Internal staff members, roles, salaries, hire dates, department assignment, and reporting manager.",
        "synonyms": ["staff", "workers", "rep", "account manager", "agent", "personnel"],
        "columns": {
            "employee_id": "Unique identifier for each employee (primary key).",
            "full_name": "Full name of the employee.",
            "email": "Corporate email address of the employee.",
            "department_id": "Foreign key linking employee to departments.department_id.",
            "role": "Job title or position of the employee.",
            "hire_date": "Date when the employee was hired (YYYY-MM-DD).",
            "salary": "Annual base salary in USD.",
            "manager_id": "Nullable self-referencing foreign key to employees.employee_id for direct manager.",
        },
        "foreign_keys": [
            ("department_id", "departments", "department_id"),
            ("manager_id", "employees", "employee_id"),
        ],
    },
    "categories": {
        "description": "Product catalog categories with optional parent category hierarchy.",
        "synonyms": ["product line", "taxonomy", "product group", "catalog category"],
        "columns": {
            "category_id": "Unique identifier for the product category (primary key).",
            "category_name": "Display name of the category (e.g., Electronics, Cloud Software, Furniture).",
            "parent_category_id": "Nullable self-reference to categories.category_id for top-level or nested categories.",
            "description": "Detailed summary of products belonging to this category.",
        },
        "foreign_keys": [
            ("parent_category_id", "categories", "category_id"),
        ],
    },
    "products": {
        "description": "Sellable products with unit price, cost price, inventory stock, active flag, and category.",
        "synonyms": ["items", "sku", "merchandise", "goods", "catalog"],
        "columns": {
            "product_id": "Unique identifier for each product (primary key).",
            "product_name": "Commercial name of the product.",
            "category_id": "Foreign key linking product to categories.category_id.",
            "unit_price": "Standard selling price per unit in USD.",
            "cost_price": "Unit manufacturing or procurement cost in USD used to compute gross margin and profit.",
            "stock_quantity": "Current available inventory units in stock.",
            "is_active": "Boolean integer flag (1 = active, 0 = discontinued).",
        },
        "foreign_keys": [
            ("category_id", "categories", "category_id"),
        ],
    },
    "customers": {
        "description": "Customer accounts with business segment, country, signup date, and optional assigned account manager.",
        "synonyms": ["clients", "buyers", "accounts", "users", "subscribers"],
        "columns": {
            "customer_id": "Unique identifier for each customer (primary key).",
            "customer_name": "Company or individual customer name.",
            "email": "Primary customer contact email.",
            "segment": "Customer tier or segment such as Enterprise, Mid-Market, SMB.",
            "country": "Customer billing country.",
            "signup_date": "Date the customer registered (YYYY-MM-DD).",
            "account_manager_id": "Nullable foreign key to employees.employee_id managing this customer.",
        },
        "foreign_keys": [
            ("account_manager_id", "employees", "employee_id"),
        ],
    },
    "orders": {
        "description": "Customer purchase orders with order date, status, total amount, optional discount, and shipping country.",
        "synonyms": ["purchases", "sales", "transactions", "invoices", "bookings"],
        "columns": {
            "order_id": "Unique identifier for each order (primary key).",
            "customer_id": "Foreign key linking order to customers.customer_id.",
            "order_date": "Date the order was placed (YYYY-MM-DD).",
            "status": "Order lifecycle status: completed, pending, cancelled, refunded.",
            "total_amount": "Net billed order total amount in USD.",
            "discount_amount": "Nullable monetary discount applied to the order in USD.",
            "shipping_country": "Destination country for order delivery.",
        },
        "foreign_keys": [
            ("customer_id", "customers", "customer_id"),
        ],
    },
    "order_items": {
        "description": "Line items inside an order detailing purchased product, quantity, unit price, and optional discount rate.",
        "synonyms": ["line items", "order lines", "basket items", "purchased items"],
        "columns": {
            "order_item_id": "Unique identifier for each order line item (primary key).",
            "order_id": "Foreign key linking line item to orders.order_id.",
            "product_id": "Foreign key linking line item to products.product_id.",
            "quantity": "Number of product units purchased in this line item.",
            "unit_price": "Selling price per unit at the time of purchase.",
            "discount_rate": "Nullable fractional discount rate (e.g., 0.10 for 10% off).",
        },
        "foreign_keys": [
            ("order_id", "orders", "order_id"),
            ("product_id", "products", "product_id"),
        ],
    },
    "payments": {
        "description": "Payment attempts and settlements associated with orders, including payment method, date, amount, and status.",
        "synonyms": ["billing", "charges", "settlements", "collections", "receipts"],
        "columns": {
            "payment_id": "Unique identifier for each payment transaction (primary key).",
            "order_id": "Foreign key linking payment to orders.order_id.",
            "payment_date": "Date the payment was processed (YYYY-MM-DD).",
            "payment_method": "Payment instrument such as credit_card, wire_transfer, ach, paypal.",
            "amount": "Payment monetary amount in USD.",
            "payment_status": "Payment status: paid, failed, pending, refunded.",
        },
        "foreign_keys": [
            ("order_id", "orders", "order_id"),
        ],
    },
    "support_tickets": {
        "description": "Customer support cases with assigned employee, created and resolved timestamps, priority, status, and CSAT score.",
        "synonyms": ["issues", "incidents", "helpdesk", "tickets", "cases", "csat"],
        "columns": {
            "ticket_id": "Unique identifier for each support ticket (primary key).",
            "customer_id": "Foreign key linking ticket to customers.customer_id.",
            "assigned_employee_id": "Nullable foreign key to employees.employee_id handling the ticket.",
            "created_at": "Timestamp when the ticket was opened (YYYY-MM-DD HH:MM:SS).",
            "resolved_at": "Nullable timestamp when the ticket was closed/resolved (NULL if still open).",
            "priority": "Ticket urgency level: low, medium, high, critical.",
            "status": "Current workflow state: open, in_progress, resolved, escalated.",
            "satisfaction_score": "Nullable post-resolution customer satisfaction rating (1.0 to 5.0).",
        },
        "foreign_keys": [
            ("customer_id", "customers", "customer_id"),
            ("assigned_employee_id", "employees", "employee_id"),
        ],
    },
}

# Undirected join adjacency graph: (table_a, table_b) -> join condition string
JOIN_GRAPH: Dict[Tuple[str, str], str] = {}
for _tbl, _meta in SCHEMA_METADATA.items():
    for _col, _ref_tbl, _ref_col in _meta["foreign_keys"]:
        if _tbl == _ref_tbl:
            continue
        JOIN_GRAPH[(_tbl, _ref_tbl)] = f"{_tbl}.{_col} = {_ref_tbl}.{_ref_col}"
        JOIN_GRAPH[(_ref_tbl, _tbl)] = f"{_ref_tbl}.{_ref_col} = {_tbl}.{_col}"


def get_schema_ddl_summary() -> str:
    """Return a clean human- and LLM-readable schema representation."""
    lines: List[str] = []
    for table_name, meta in SCHEMA_METADATA.items():
        cols = ", ".join(meta["columns"].keys())
        lines.append(f"TABLE {table_name} ({cols}) -- {meta['description']}")
        for col, ref_tbl, ref_col in meta["foreign_keys"]:
            lines.append(f"  FK: {table_name}.{col} -> {ref_tbl}.{ref_col}")
    return "\n".join(lines)
