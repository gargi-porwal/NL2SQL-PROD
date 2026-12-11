"""Deterministic seeding for the canonical snapshot database and test-suite variants."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import List

from nl2sql_eval.config import SNAPSHOT_DB_PATH
from nl2sql_eval.db.schema import SCHEMA_DDL


def _insert_canonical_data(conn: sqlite3.Connection, variant: str = "canonical") -> None:
    """Populate deterministic enterprise rows; supports perturbed test-suite variants."""
    scale = 1.0 if variant == "canonical" else (1.5 if variant == "scaled" else 1.0)

    departments = [
        (1, "Engineering", "San Francisco", 2400000.0 * scale),
        (2, "Sales", "New York", 1800000.0 * scale),
        (3, "Customer Support", "Austin", 950000.0 * scale),
        (4, "Finance", "Chicago", 720000.0 * scale),
        (5, "Operations", "Seattle", 1100000.0 * scale),
    ]
    conn.executemany(
        "INSERT INTO departments (department_id, department_name, location, annual_budget) VALUES (?, ?, ?, ?)",
        departments,
    )

    employees = [
        (1, "Alice Mercer", "alice.mercer@corp.io", 1, "VP Engineering", "2020-02-10", 215000.0 * scale, None),
        (2, "Bob Vance", "bob.vance@corp.io", 2, "VP Sales", "2020-04-01", 205000.0 * scale, None),
        (3, "Clara Diaz", "clara.diaz@corp.io", 1, "Senior Staff Engineer", "2021-06-15", 178000.0 * scale, 1),
        (4, "David Kim", "david.kim@corp.io", 2, "Enterprise Account Executive", "2022-01-12", 142000.0 * scale, 2),
        (5, "Elena Rostova", "elena.rostova@corp.io", 2, "Mid-Market AE", "2023-03-20", 118000.0 * scale, 2),
        (6, "Frank Castle", "frank.castle@corp.io", 3, "Support Lead", "2021-09-05", 105000.0 * scale, None),
        (7, "Grace Hopper", "grace.hopper@corp.io", 3, "Support Specialist", "2024-02-01", 78000.0 * scale, 6),
        (8, "Henry Wu", "henry.wu@corp.io", 4, "Financial Controller", "2021-11-18", 136000.0 * scale, None),
        (9, "Iris Patel", "iris.patel@corp.io", 5, "Operations Manager", "2022-07-07", 124000.0 * scale, None),
        (10, "Jack Ryan", "jack.ryan@corp.io", 3, "Technical Support Engineer", "2025-01-15", 86000.0 * scale, 6),
    ]
    conn.executemany(
        """INSERT INTO employees
        (employee_id, full_name, email, department_id, role, hire_date, salary, manager_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        employees,
    )

    categories = [
        (1, "Software", None, "Enterprise and developer software licenses"),
        (2, "Hardware", None, "Physical compute, networking, and workstation equipment"),
        (3, "Cloud Analytics", 1, "Managed analytics, BI, and warehouse add-ons"),
        (4, "Security Suites", 1, "Identity, compliance, and threat monitoring licenses"),
        (5, "Accessories", 2, "Peripherals, docks, and ergonomic accessories"),
    ]
    conn.executemany(
        "INSERT INTO categories (category_id, category_name, parent_category_id, description) VALUES (?, ?, ?, ?)",
        categories,
    )

    products = [
        (1, "DataPulse Pro", 3, 1200.0 * scale, 320.0 * scale, 999, 1),
        (2, "QueryGuard Shield", 4, 850.0 * scale, 210.0 * scale, 500, 1),
        (3, "ComputeNode X1", 2, 3400.0 * scale, 2100.0 * scale, 42, 1),
        (4, "ErgoDock USB-C", 5, 180.0 * scale, 75.0 * scale, 210, 1),
        (5, "StreamLake Enterprise", 3, 2500.0 * scale, 600.0 * scale, 300, 1),
        (6, "ZeroTrust Gateway", 4, 1500.0 * scale, 480.0 * scale, 150, 1),
        (7, "Legacy Monitor 24", 2, 260.0 * scale, 190.0 * scale, 0, 0),
        (8, "MechKey Pro", 5, 145.0 * scale, 52.0 * scale, 180, 1),
    ]
    conn.executemany(
        """INSERT INTO products
        (product_id, product_name, category_id, unit_price, cost_price, stock_quantity, is_active)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        products,
    )

    customers = [
        (1, "Acme Corp", "ops@acme.com", "Enterprise", "USA", "2023-01-15", 4),
        (2, "Globex Ltd", "procurement@globex.co.uk", "Enterprise", "UK", "2023-05-22", 4),
        (3, "Initech Systems", "it@initech.io", "Mid-Market", "USA", "2024-02-10", 5),
        (4, "Umbrella GmbH", "billing@umbrella.de", "Enterprise", "Germany", "2024-04-18", 4),
        (5, "Soylent Foods", "team@soylent.ca", "SMB", "Canada", "2024-08-03", 5),
        (6, "Stark Labs", "finance@starklabs.com", "Enterprise", "USA", "2024-11-12", 4),
        (7, "Wayne Retail", "admin@wayneretail.com", "Mid-Market", "UK", "2025-01-20", 5),
        (8, "Hooli India", "cloud@hooli.in", "SMB", "India", "2025-03-14", None),
        (9, "Pied Piper", "founders@piedpiper.com", "SMB", "USA", "2025-06-01", None),
        (10, "Massive Dynamic", "vendor@massivedynamic.de", "Enterprise", "Germany", "2025-09-09", 4),
        (11, "Northwind Traders", "hello@northwind.ca", "SMB", "Canada", "2026-01-10", None),
        (12, "Vandelay Imports", "art@vandelay.com", "Mid-Market", "USA", "2026-02-14", 5),
    ]
    conn.executemany(
        """INSERT INTO customers
        (customer_id, customer_name, email, segment, country, signup_date, account_manager_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        customers,
    )

    # Note: customers 11 and 12 have NO orders (important for LEFT JOIN / zero-order tests).
    orders = [
        (101, 1, "2025-01-15", "completed", 5900.0 * scale, 200.0 * scale, "USA"),
        (102, 2, "2025-02-20", "completed", 3400.0 * scale, None, "UK"),
        (103, 3, "2025-03-10", "completed", 2050.0 * scale, 150.0 * scale, "USA"),
        (104, 4, "2025-05-04", "cancelled", 1500.0 * scale, None, "Germany"),
        (105, 1, "2025-06-18", "completed", 7500.0 * scale, 500.0 * scale, "USA"),
        (106, 5, "2025-07-22", "completed", 505.0 * scale, None, "Canada"),
        (107, 6, "2025-09-11", "completed", 8300.0 * scale, 300.0 * scale, "USA"),
        (108, 7, "2025-10-25", "refunded", 1200.0 * scale, 100.0 * scale, "UK"),
        (109, 2, "2025-11-30", "completed", 4000.0 * scale, None, "UK"),
        (110, 8, "2025-12-19", "completed", 1030.0 * scale, 50.0 * scale, "India"),
        (111, 1, "2026-01-14", "completed", 4900.0 * scale, 100.0 * scale, "USA"),
        (112, 4, "2026-02-08", "completed", 6800.0 * scale, None, "Germany"),
        (113, 6, "2026-03-21", "pending", 2500.0 * scale, None, "USA"),
        (114, 9, "2026-04-11", "completed", 1560.0 * scale, 40.0 * scale, "USA"),
        (115, 10, "2026-05-19", "completed", 9400.0 * scale, 600.0 * scale, "Germany"),
        (116, 3, "2026-06-27", "completed", 2380.0 * scale, None, "USA"),
    ]
    conn.executemany(
        """INSERT INTO orders
        (order_id, customer_id, order_date, status, total_amount, discount_amount, shipping_country)
        VALUES (?, ?, ?, ?, ?, ?, ?)""",
        orders,
    )

    order_items = [
        (1, 101, 1, 2, 1200.0 * scale, 0.05),
        (2, 101, 3, 1, 3400.0 * scale, None),
        (3, 101, 4, 1, 180.0 * scale, None),
        (4, 102, 3, 1, 3400.0 * scale, None),
        (5, 103, 1, 1, 1200.0 * scale, None),
        (6, 103, 2, 1, 850.0 * scale, 0.10),
        (7, 104, 6, 1, 1500.0 * scale, None),
        (8, 105, 5, 3, 2500.0 * scale, 0.05),
        (9, 106, 4, 2, 180.0 * scale, None),
        (10, 106, 8, 1, 145.0 * scale, None),
        (11, 107, 5, 2, 2500.0 * scale, None),
        (12, 107, 6, 2, 1500.0 * scale, 0.10),
        (13, 107, 8, 2, 145.0 * scale, None),
        (14, 108, 1, 1, 1200.0 * scale, None),
        (15, 109, 5, 1, 2500.0 * scale, None),
        (16, 109, 6, 1, 1500.0 * scale, None),
        (17, 110, 2, 1, 850.0 * scale, None),
        (18, 110, 4, 1, 180.0 * scale, None),
        (19, 111, 3, 1, 3400.0 * scale, None),
        (20, 111, 6, 1, 1500.0 * scale, 0.05),
        (21, 112, 3, 2, 3400.0 * scale, None),
        (22, 113, 5, 1, 2500.0 * scale, None),
        (23, 114, 1, 1, 1200.0 * scale, None),
        (24, 114, 4, 2, 180.0 * scale, None),
        (25, 115, 5, 3, 2500.0 * scale, 0.08),
        (26, 115, 2, 2, 850.0 * scale, None),
        (27, 115, 4, 2, 180.0 * scale, None),
        (28, 116, 2, 2, 850.0 * scale, None),
        (29, 116, 4, 3, 180.0 * scale, None),
        (30, 116, 8, 1, 145.0 * scale, None),
    ]
    conn.executemany(
        """INSERT INTO order_items
        (order_item_id, order_id, product_id, quantity, unit_price, discount_rate)
        VALUES (?, ?, ?, ?, ?, ?)""",
        order_items,
    )

    payments = [
        (1, 101, "2025-01-16", "wire_transfer", 5900.0 * scale, "paid"),
        (2, 102, "2025-02-20", "credit_card", 3400.0 * scale, "paid"),
        (3, 103, "2025-03-11", "ach", 2050.0 * scale, "paid"),
        (4, 104, "2025-05-04", "credit_card", 1500.0 * scale, "failed"),
        (5, 105, "2025-06-19", "wire_transfer", 7500.0 * scale, "paid"),
        (6, 106, "2025-07-22", "paypal", 505.0 * scale, "paid"),
        (7, 107, "2025-09-12", "wire_transfer", 8300.0 * scale, "paid"),
        (8, 108, "2025-10-26", "credit_card", 1200.0 * scale, "refunded"),
        (9, 109, "2025-12-01", "ach", 4000.0 * scale, "paid"),
        (10, 110, "2025-12-19", "paypal", 1030.0 * scale, "paid"),
        (11, 111, "2026-01-15", "wire_transfer", 4900.0 * scale, "paid"),
        (12, 112, "2026-02-09", "wire_transfer", 6800.0 * scale, "paid"),
        (13, 113, "2026-03-21", "ach", 2500.0 * scale, "pending"),
        (14, 114, "2026-04-11", "credit_card", 1560.0 * scale, "paid"),
        (15, 115, "2026-05-20", "wire_transfer", 9400.0 * scale, "paid"),
        (16, 116, "2026-06-27", "credit_card", 2380.0 * scale, "paid"),
    ]
    conn.executemany(
        """INSERT INTO payments
        (payment_id, order_id, payment_date, payment_method, amount, payment_status)
        VALUES (?, ?, ?, ?, ?, ?)""",
        payments,
    )

    support_tickets = [
        (1, 1, 6, "2025-02-01 09:00:00", "2025-02-01 15:00:00", "high", "resolved", 4.8),
        (2, 2, 7, "2025-03-15 10:30:00", "2025-03-16 10:30:00", "medium", "resolved", 4.2),
        (3, 3, 7, "2025-04-10 14:00:00", None, "critical", "escalated", None),
        (4, 1, 10, "2025-08-05 08:15:00", "2025-08-05 12:15:00", "low", "resolved", 5.0),
        (5, 4, 6, "2025-11-12 11:00:00", "2025-11-14 11:00:00", "high", "resolved", 3.5),
        (6, 6, 10, "2026-01-20 13:00:00", "2026-01-20 19:00:00", "critical", "resolved", 4.6),
        (7, 8, None, "2026-02-18 16:45:00", None, "medium", "open", None),
        (8, 10, 6, "2026-04-02 09:30:00", "2026-04-03 09:30:00", "high", "resolved", 4.0),
        (9, 7, 7, "2026-05-10 10:00:00", None, "low", "in_progress", None),
        (10, 5, None, "2026-06-15 17:20:00", None, "critical", "open", None),
    ]
    if variant == "extra_rows":
        support_tickets.append(
            (11, 2, 10, "2026-06-20 08:00:00", "2026-06-20 10:00:00", "high", "resolved", 4.9)
        )
    conn.executemany(
        """INSERT INTO support_tickets
        (ticket_id, customer_id, assigned_employee_id, created_at, resolved_at, priority, status, satisfaction_score)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        support_tickets,
    )


def build_sqlite_db(db_path: Path, variant: str = "canonical", force_rebuild: bool = False) -> Path:
    """Create and seed a deterministic SQLite database snapshot."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        if not force_rebuild:
            return db_path
        db_path.unlink()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_DDL)
        _insert_canonical_data(conn, variant=variant)
        conn.commit()
    finally:
        conn.close()
    return db_path


def ensure_snapshot_db(db_path: Path | None = None, force_rebuild: bool = False) -> Path:
    """Ensure the canonical snapshot database exists and return its path."""
    target = db_path or SNAPSHOT_DB_PATH
    return build_sqlite_db(target, variant="canonical", force_rebuild=force_rebuild)


def build_test_suite_databases(base_dir: Path | None = None) -> List[Path]:
    """Create perturbed test-suite SQLite snapshots for semantic equivalence testing."""
    target_dir = base_dir or (SNAPSHOT_DB_PATH.parent / "test_suite_snapshots")
    target_dir.mkdir(parents=True, exist_ok=True)
    variants = ["scaled", "extra_rows"]
    paths: List[Path] = []
    for variant in variants:
        p = target_dir / f"suite_{variant}.db"
        build_sqlite_db(p, variant=variant, force_rebuild=False)
        paths.append(p)
    return paths
