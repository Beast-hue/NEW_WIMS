"""Live MySQL queries for Manager, Employee, and Storekeeper dashboards."""

from __future__ import annotations

from typing import Any

from config import get_session_timeout_minutes
from database.db import fetch_all, fetch_one
from services.inventory_service import compute_stock_status, get_stock_threshold_settings


def get_manager_kpis() -> dict[str, int]:
    """Return live Manager dashboard KPI counts from MySQL."""
    timeout = get_session_timeout_minutes()
    inv = fetch_one(
        """
        SELECT COUNT(*) AS total_products,
               COALESCE(SUM(quantity), 0) AS total_units
        FROM products
        """
    ) or {"total_products": 0, "total_units": 0}

    cats = fetch_one("SELECT COUNT(*) AS total_categories FROM categories") or {"total_categories": 0}
    emps = fetch_one("SELECT COUNT(*) AS total_employees FROM employees") or {"total_employees": 0}
    online_emps = fetch_one(
        """
        SELECT COUNT(*) AS online_employees
        FROM users u
        JOIN employees e ON e.user_id = u.id
        WHERE u.is_online = 1
          AND u.is_active = 1
          AND u.last_seen_at >= DATE_SUB(NOW(), INTERVAL %s MINUTE)
        """,
        (timeout,),
    ) or {"online_employees": 0}
    orders = fetch_one("SELECT COUNT(*) AS total_orders FROM orders") or {"total_orders": 0}

    return {
        "total_products": int(inv["total_products"]),
        "total_units": int(inv["total_units"]),
        "total_categories": int(cats["total_categories"]),
        "total_employees": int(emps["total_employees"]),
        "online_employees": int(online_emps["online_employees"]),
        "total_orders": int(orders["total_orders"]),
    }


def get_staff_kpis(user: dict[str, Any]) -> dict[str, int]:
    """Return simplified role-permitted KPI counts for Employee or Storekeeper."""
    inv = fetch_one(
        """
        SELECT COUNT(*) AS total_products,
               COALESCE(SUM(quantity), 0) AS total_units
        FROM products
        """
    ) or {"total_products": 0, "total_units": 0}

    low_count = fetch_one(
        "SELECT COUNT(*) AS low_stock_count FROM products WHERE quantity <= reorder_level"
    ) or {"low_stock_count": 0}

    if user.get("role") == "employee" and user.get("employee_id"):
        ord_row = fetch_one(
            """
            SELECT COUNT(*) AS open_orders
            FROM orders
            WHERE order_status IN ('Pending', 'Processing')
              AND (assigned_employee_id = %s OR assigned_employee_id IS NULL)
            """,
            (user["employee_id"],),
        )
    else:
        ord_row = fetch_one(
            "SELECT COUNT(*) AS open_orders FROM orders WHERE order_status IN ('Pending', 'Processing')"
        )

    return {
        "total_products": int(inv["total_products"]),
        "total_units": int(inv["total_units"]),
        "low_stock_count": int(low_count["low_stock_count"]),
        "open_orders": int((ord_row or {"open_orders": 0})["open_orders"]),
    }


def get_stock_alerts_and_distribution() -> dict[str, Any]:
    """Return all products categorized into LOW, MEDIUM, and HIGH stock buckets."""
    settings = get_stock_threshold_settings()
    rows = fetch_all(
        """
        SELECT p.id, p.sku, p.name, c.name AS category_name,
               p.quantity, p.unit_of_measurement, p.reorder_level, p.warehouse_location
        FROM products p
        JOIN categories c ON c.id = p.category_id
        ORDER BY p.quantity ASC, p.name ASC
        """
    )
    counts = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
    items: list[dict[str, Any]] = []
    for row in rows:
        status = compute_stock_status(row["quantity"], row["reorder_level"], settings)
        counts[status] += 1
        row["stock_status"] = status
        items.append(row)

    return {
        "counts": counts,
        "items": items,
        "settings": settings,
    }


def get_category_chart_data() -> list[dict[str, Any]]:
    """Return product count and total stock units per category."""
    return fetch_all(
        """
        SELECT c.name AS category,
               COUNT(p.id) AS product_count,
               COALESCE(SUM(p.quantity), 0) AS total_units,
               COALESCE(SUM(p.quantity * p.unit_price), 0) AS inventory_value
        FROM categories c
        LEFT JOIN products p ON p.category_id = c.id
        GROUP BY c.id, c.name
        ORDER BY total_units DESC, c.name ASC
        """
    )


def get_weekly_stock_flow(days: int = 7) -> list[dict[str, Any]]:
    """Return daily Stock IN and Stock OUT totals for the last N days."""
    return fetch_all(
        """
        SELECT DATE(transaction_timestamp) AS tx_date,
               transaction_type,
               COALESCE(SUM(quantity), 0) AS total_quantity
        FROM stock_transactions
        WHERE transaction_timestamp >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
        GROUP BY DATE(transaction_timestamp), transaction_type
        ORDER BY tx_date ASC
        """,
        (max(1, days - 1),),
    )


def get_monthly_transaction_analysis(months: int = 6) -> list[dict[str, Any]]:
    """Return monthly Stock IN and Stock OUT totals for the last N months."""
    return fetch_all(
        """
        SELECT DATE_FORMAT(transaction_timestamp, '%Y-%m') AS month_key,
               DATE_FORMAT(transaction_timestamp, '%b %Y') AS month_label,
               transaction_type,
               COALESCE(SUM(quantity), 0) AS total_quantity,
               COUNT(*) AS tx_count
        FROM stock_transactions
        WHERE transaction_timestamp >= DATE_SUB(DATE_FORMAT(CURDATE(), '%Y-%m-01'), INTERVAL %s MONTH)
        GROUP BY month_key, month_label, transaction_type
        ORDER BY month_key ASC
        """,
        (max(1, months - 1),),
    )


def get_order_status_analysis() -> list[dict[str, Any]]:
    """Return order counts and total units grouped by order status."""
    return fetch_all(
        """
        SELECT order_status,
               COUNT(*) AS order_count,
               COALESCE(SUM(order_quantity), 0) AS total_units
        FROM orders
        GROUP BY order_status
        ORDER BY FIELD(order_status, 'Pending', 'Processing', 'Completed', 'Cancelled')
        """
    )
