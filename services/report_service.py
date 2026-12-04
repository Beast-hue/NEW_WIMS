"""Weekly and monthly report generation, automatic scheduling, and CSV/PDF export."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta
from typing import Any

from database.db import fetch_all, fetch_one, get_connection
from services.inventory_service import compute_stock_status, get_stock_threshold_settings
from utils.pdf_export import build_report_pdf


def _json_default(obj: Any) -> str:
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    return str(obj)


def get_completed_week_range(reference_date: date | None = None) -> tuple[date, date]:
    """Return (Monday, Sunday) of the most recently completed week."""
    ref = reference_date or date.today()
    current_week_monday = ref - timedelta(days=ref.weekday())
    prev_monday = current_week_monday - timedelta(days=7)
    prev_sunday = current_week_monday - timedelta(days=1)
    return prev_monday, prev_sunday


def get_current_week_range(reference_date: date | None = None) -> tuple[date, date]:
    """Return (Monday, Sunday) of the current calendar week."""
    ref = reference_date or date.today()
    monday = ref - timedelta(days=ref.weekday())
    sunday = monday + timedelta(days=6)
    return monday, sunday


def get_completed_month_range(reference_date: date | None = None) -> tuple[date, date]:
    """Return (first_day, last_day) of the previous calendar month."""
    ref = reference_date or date.today()
    first_of_this_month = ref.replace(day=1)
    last_of_prev_month = first_of_this_month - timedelta(days=1)
    first_of_prev_month = last_of_prev_month.replace(day=1)
    return first_of_prev_month, last_of_prev_month


def get_current_month_range(reference_date: date | None = None) -> tuple[date, date]:
    """Return (first_day, last_day) of the current calendar month."""
    ref = reference_date or date.today()
    first = ref.replace(day=1)
    if ref.month == 12:
        next_first = date(ref.year + 1, 1, 1)
    else:
        next_first = date(ref.year, ref.month + 1, 1)
    return first, next_first - timedelta(days=1)


def _fetch_stock_movements(period_start: date, period_end: date, tx_type: str | None = None) -> list[dict[str, Any]]:
    type_clause = "AND st.transaction_type = %s" if tx_type else ""
    params: list[Any] = [period_start, period_end]
    if tx_type:
        params.append(tx_type)
    return fetch_all(
        f"""
        SELECT st.id, p.sku, p.name AS product_name, st.transaction_type,
               st.quantity, st.previous_quantity, st.new_quantity,
               u.username AS performed_by, COALESCE(o.order_code, '-') AS order_code,
               COALESCE(st.notes, '') AS notes, st.transaction_timestamp
        FROM stock_transactions st
        JOIN products p ON p.id = st.product_id
        JOIN users u ON u.id = st.performed_by_user_id
        LEFT JOIN orders o ON o.id = st.order_id
        WHERE DATE(st.transaction_timestamp) BETWEEN %s AND %s
          {type_clause}
        ORDER BY st.transaction_timestamp DESC
        """,
        params,
    )


def _fetch_products_added(period_start: date, period_end: date) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT p.id, p.sku, p.name, c.name AS category_name,
               p.quantity, p.unit_of_measurement, p.unit_price, p.created_at
        FROM products p
        JOIN categories c ON c.id = p.category_id
        WHERE DATE(p.created_at) BETWEEN %s AND %s
        ORDER BY p.created_at DESC
        """,
        (period_start, period_end),
    )


def _fetch_low_stock_products() -> list[dict[str, Any]]:
    settings = get_stock_threshold_settings()
    rows = fetch_all(
        """
        SELECT p.id, p.sku, p.name, c.name AS category_name,
               p.quantity, p.unit_of_measurement, p.reorder_level, p.warehouse_location
        FROM products p
        JOIN categories c ON c.id = p.category_id
        WHERE p.quantity <= p.reorder_level
        ORDER BY p.quantity ASC, p.name ASC
        """
    )
    for r in rows:
        r["stock_status"] = compute_stock_status(r["quantity"], r["reorder_level"], settings)
    return rows


def _fetch_orders_in_period(period_start: date, period_end: date) -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT o.order_code,
               COALESCE(c.name, o.counterparty_name, 'Supplier') AS customer_name,
               p.sku AS product_sku, p.name AS product_name,
               o.order_quantity, o.transaction_type, o.order_status, o.order_date
        FROM orders o
        JOIN products p ON p.id = o.product_id
        LEFT JOIN customers c ON c.id = o.customer_id
        WHERE DATE(o.order_date) BETWEEN %s AND %s
        ORDER BY o.order_date DESC
        """,
        (period_start, period_end),
    )


def _fetch_current_inventory_summary() -> list[dict[str, Any]]:
    settings = get_stock_threshold_settings()
    rows = fetch_all(
        """
        SELECT p.id, p.sku, p.name, c.name AS category_name,
               p.quantity, p.unit_of_measurement, p.reorder_level,
               p.warehouse_location, p.unit_price
        FROM products p
        JOIN categories c ON c.id = p.category_id
        ORDER BY c.name ASC, p.name ASC
        """
    )
    for row in rows:
        row["unit_price"] = float(row["unit_price"])
        row["stock_value"] = round(row["quantity"] * row["unit_price"], 2)
        row["stock_status"] = compute_stock_status(row["quantity"], row["reorder_level"], settings)
    return rows


def build_weekly_report_payload(period_start: date, period_end: date) -> dict[str, Any]:
    """Assemble all 6 required sections for a Weekly Report."""
    stock_in = _fetch_stock_movements(period_start, period_end, "IN")
    stock_out = _fetch_stock_movements(period_start, period_end, "OUT")
    products_added = _fetch_products_added(period_start, period_end)
    low_stock = _fetch_low_stock_products()
    orders = _fetch_orders_in_period(period_start, period_end)
    inventory = _fetch_current_inventory_summary()

    total_in = sum(int(r["quantity"]) for r in stock_in)
    total_out = sum(int(r["quantity"]) for r in stock_out)
    total_units = sum(int(r["quantity"]) for r in inventory)
    total_value = round(sum(float(r["stock_value"]) for r in inventory), 2)

    return {
        "report_type": "Weekly",
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "kpis": {
            "weekly_stock_in_units": total_in,
            "weekly_stock_out_units": total_out,
            "products_added_count": len(products_added),
            "low_stock_products_count": len(low_stock),
            "orders_count": len(orders),
            "current_total_units": total_units,
            "current_inventory_value": total_value,
        },
        "stock_in": stock_in,
        "stock_out": stock_out,
        "products_added": products_added,
        "low_stock_products": low_stock,
        "customer_orders": orders,
        "current_inventory_summary": inventory,
    }


def build_monthly_report_payload(period_start: date, period_end: date) -> dict[str, Any]:
    """Assemble all 6 required sections for a Monthly Report."""
    movements = _fetch_stock_movements(period_start, period_end, None)
    inventory = _fetch_current_inventory_summary()
    low_stock = _fetch_low_stock_products()
    orders = _fetch_orders_in_period(period_start, period_end)

    product_movement = fetch_all(
        """
        SELECT p.sku, p.name AS product_name, c.name AS category_name,
               COALESCE(SUM(CASE WHEN st.transaction_type = 'IN' THEN st.quantity ELSE 0 END), 0) AS total_in,
               COALESCE(SUM(CASE WHEN st.transaction_type = 'OUT' THEN st.quantity ELSE 0 END), 0) AS total_out,
               COUNT(st.id) AS transaction_count,
               p.quantity AS closing_stock
        FROM products p
        JOIN categories c ON c.id = p.category_id
        LEFT JOIN stock_transactions st
               ON st.product_id = p.id
              AND DATE(st.transaction_timestamp) BETWEEN %s AND %s
        GROUP BY p.id, p.sku, p.name, c.name, p.quantity
        ORDER BY (total_in + total_out) DESC, p.name ASC
        """,
        (period_start, period_end),
    )

    category_inventory = fetch_all(
        """
        SELECT c.name AS category_name,
               COUNT(p.id) AS product_count,
               COALESCE(SUM(p.quantity), 0) AS total_units,
               COALESCE(SUM(CASE WHEN p.quantity <= p.reorder_level THEN 1 ELSE 0 END), 0) AS low_stock_items,
               COALESCE(SUM(p.quantity * p.unit_price), 0) AS stock_value
        FROM categories c
        LEFT JOIN products p ON p.category_id = c.id
        GROUP BY c.id, c.name
        ORDER BY total_units DESC, c.name ASC
        """
    )
    for row in category_inventory:
        row["stock_value"] = round(float(row["stock_value"]), 2)

    order_summary = fetch_all(
        """
        SELECT order_status, transaction_type,
               COUNT(*) AS order_count,
               COALESCE(SUM(order_quantity), 0) AS total_units
        FROM orders
        WHERE DATE(order_date) BETWEEN %s AND %s
        GROUP BY order_status, transaction_type
        ORDER BY order_status ASC
        """,
        (period_start, period_end),
    )

    total_in = sum(int(r["quantity"]) for r in movements if r["transaction_type"] == "IN")
    total_out = sum(int(r["quantity"]) for r in movements if r["transaction_type"] == "OUT")
    total_units = sum(int(r["quantity"]) for r in inventory)
    total_value = round(sum(float(r["stock_value"]) for r in inventory), 2)

    return {
        "report_type": "Monthly",
        "period_start": period_start.isoformat(),
        "period_end": period_end.isoformat(),
        "kpis": {
            "monthly_stock_in_units": total_in,
            "monthly_stock_out_units": total_out,
            "total_transactions": len(movements),
            "total_products": len(inventory),
            "current_total_units": total_units,
            "current_inventory_value": total_value,
            "orders_count": len(orders),
            "low_stock_products_count": len(low_stock),
        },
        "monthly_stock_movements": movements,
        "monthly_inventory_summary": inventory,
        "product_wise_movement": product_movement,
        "category_wise_inventory": category_inventory,
        "customer_order_summary": order_summary,
        "orders_detail": orders,
        "low_stock_products": low_stock,
    }


def export_report_csv(payload: dict[str, Any]) -> str:
    """Serialize a Weekly or Monthly report payload into a multi-section CSV string."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["Warehouse Inventory Management System Report"])
    writer.writerow(["Report Type", payload["report_type"]])
    writer.writerow(["Period Start", payload["period_start"]])
    writer.writerow(["Period End", payload["period_end"]])
    writer.writerow([])

    writer.writerow(["KPI Summary"])
    writer.writerow(["Metric", "Value"])
    for key, val in payload.get("kpis", {}).items():
        writer.writerow([key.replace("_", " ").title(), val])
    writer.writerow([])

    def write_table(title: str, rows: list[dict[str, Any]]) -> None:
        writer.writerow([title])
        if not rows:
            writer.writerow(["No records found for this period"])
            writer.writerow([])
            return
        headers = list(rows[0].keys())
        writer.writerow(headers)
        for row in rows:
            writer.writerow([_json_default(row.get(h, "")) for h in headers])
        writer.writerow([])

    if payload["report_type"] == "Weekly":
        write_table("Weekly Stock IN", payload.get("stock_in", []))
        write_table("Weekly Stock OUT", payload.get("stock_out", []))
        write_table("Products Added", payload.get("products_added", []))
        write_table("Low-Stock Products", payload.get("low_stock_products", []))
        write_table("Customer Orders", payload.get("customer_orders", []))
        write_table("Current Inventory Summary", payload.get("current_inventory_summary", []))
    else:
        write_table("Monthly Stock IN and OUT", payload.get("monthly_stock_movements", []))
        write_table("Product-wise Stock Movement", payload.get("product_wise_movement", []))
        write_table("Category-wise Inventory", payload.get("category_wise_inventory", []))
        write_table("Customer Order Summary", payload.get("customer_order_summary", []))
        write_table("Low-Stock Product Summary", payload.get("low_stock_products", []))
        write_table("Monthly Inventory Summary", payload.get("monthly_inventory_summary", []))

    return buf.getvalue()


def export_report_pdf(payload: dict[str, Any], generated_by: str = "System", created_at: str = "") -> bytes:
    """Render a Weekly or Monthly report payload as a multi-page PDF document."""
    rtype = payload["report_type"]
    kpis_dict = payload.get("kpis", {})
    kpi_items = [(k.replace("_", " ").title(), str(v)) for k, v in kpis_dict.items()]
    meta = [
        ("Reporting Period", f"{payload['period_start']} to {payload['period_end']}"),
        ("Generated By", generated_by),
        ("Generated At", created_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    ]

    sections: list[dict[str, Any]] = []
    if rtype == "Weekly":
        sections.append({
            "title": "Weekly Stock IN",
            "headers": ["SKU", "Product", "Qty", "By", "Timestamp"],
            "widths": [80, 185, 50, 85, 115],
            "rows": [
                [r["sku"], r["product_name"], r["quantity"], r["performed_by"], str(r["transaction_timestamp"])[:16]]
                for r in payload.get("stock_in", [])
            ],
        })
        sections.append({
            "title": "Weekly Stock OUT",
            "headers": ["SKU", "Product", "Qty", "By", "Timestamp"],
            "widths": [80, 185, 50, 85, 115],
            "rows": [
                [r["sku"], r["product_name"], r["quantity"], r["performed_by"], str(r["transaction_timestamp"])[:16]]
                for r in payload.get("stock_out", [])
            ],
        })
        sections.append({
            "title": "Products Added",
            "headers": ["SKU", "Product", "Category", "Qty", "Unit Price"],
            "widths": [85, 175, 115, 60, 80],
            "rows": [
                [r["sku"], r["name"], r["category_name"], r["quantity"], f"${float(r['unit_price']):.2f}"]
                for r in payload.get("products_added", [])
            ],
        })
        sections.append({
            "title": "Low-Stock Products",
            "headers": ["SKU", "Product", "Qty", "Reorder", "Location"],
            "widths": [85, 185, 55, 65, 125],
            "rows": [
                [r["sku"], r["name"], r["quantity"], r["reorder_level"], r["warehouse_location"]]
                for r in payload.get("low_stock_products", [])
            ],
        })
        sections.append({
            "title": "Customer Orders",
            "headers": ["Order ID", "Counterparty", "Product", "Qty", "Status"],
            "widths": [90, 130, 155, 55, 85],
            "rows": [
                [r["order_code"], r["customer_name"], r["product_name"], r["order_quantity"], r["order_status"]]
                for r in payload.get("customer_orders", [])
            ],
        })
        sections.append({
            "title": "Current Inventory Summary",
            "headers": ["SKU", "Product", "Qty", "Status", "Value"],
            "widths": [85, 200, 55, 75, 100],
            "rows": [
                [r["sku"], r["name"], r["quantity"], r["stock_status"], f"${float(r['stock_value']):.2f}"]
                for r in payload.get("current_inventory_summary", [])
            ],
        })
    else:
        sections.append({
            "title": "Product-wise Stock Movement",
            "headers": ["SKU", "Product", "IN", "OUT", "Closing"],
            "widths": [85, 225, 65, 65, 75],
            "rows": [
                [r["sku"], r["product_name"], r["total_in"], r["total_out"], r["closing_stock"]]
                for r in payload.get("product_wise_movement", [])
            ],
        })
        sections.append({
            "title": "Category-wise Inventory",
            "headers": ["Category", "Products", "Total Units", "Low Items", "Value"],
            "widths": [165, 70, 85, 75, 120],
            "rows": [
                [r["category_name"], r["product_count"], r["total_units"], r["low_stock_items"], f"${float(r['stock_value']):.2f}"]
                for r in payload.get("category_wise_inventory", [])
            ],
        })
        sections.append({
            "title": "Customer Order Summary",
            "headers": ["Order Status", "Type", "Orders", "Total Units"],
            "widths": [150, 140, 105, 120],
            "rows": [
                [r["order_status"], r["transaction_type"], r["order_count"], r["total_units"]]
                for r in payload.get("customer_order_summary", [])
            ],
        })
        sections.append({
            "title": "Low-Stock Product Summary",
            "headers": ["SKU", "Product", "Qty", "Reorder", "Location"],
            "widths": [85, 185, 55, 65, 125],
            "rows": [
                [r["sku"], r["name"], r["quantity"], r["reorder_level"], r["warehouse_location"]]
                for r in payload.get("low_stock_products", [])
            ],
        })
        sections.append({
            "title": "Monthly Inventory Summary",
            "headers": ["SKU", "Product", "Category", "Qty", "Value"],
            "widths": [80, 175, 115, 55, 90],
            "rows": [
                [r["sku"], r["name"], r["category_name"], r["quantity"], f"${float(r['stock_value']):.2f}"]
                for r in payload.get("monthly_inventory_summary", [])
            ],
        })

    return build_report_pdf(
        title=f"Warehouse {rtype} Inventory Report",
        subtitle="Design and Development of a Web Based Warehouse Inventory Management System",
        metadata=meta,
        kpis=kpi_items,
        sections=sections,
    )


def save_report_if_missing(
    report_type: str,
    period_start: date,
    period_end: date,
    generated_by: str = "Auto-Scheduler",
) -> tuple[bool, int | None]:
    """Persist a Weekly or Monthly report if one does not already exist for that period."""
    existing = fetch_one(
        """
        SELECT id FROM reports
        WHERE report_type = %s AND period_start = %s AND period_end = %s
        """,
        (report_type, period_start, period_end),
    )
    if existing:
        return False, existing["id"]

    payload = (
        build_weekly_report_payload(period_start, period_end)
        if report_type == "Weekly"
        else build_monthly_report_payload(period_start, period_end)
    )
    csv_text = export_report_csv(payload)
    json_text = json.dumps(payload, default=_json_default)
    prefix = "WKR" if report_type == "Weekly" else "MNR"
    report_code = f"{prefix}-{period_start.strftime('%Y%m%d')}-{period_end.strftime('%Y%m%d')}"

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT IGNORE INTO reports (
                    report_code, report_type, period_start, period_end,
                    generated_by, summary_json, report_csv
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (report_code, report_type, period_start, period_end, generated_by, json_text, csv_text),
            )
            conn.commit()
            created = cursor.rowcount > 0
            report_id = cursor.lastrowid if created else None
            if not report_id:
                row = fetch_one(
                    "SELECT id FROM reports WHERE report_type = %s AND period_start = %s AND period_end = %s",
                    (report_type, period_start, period_end),
                )
                report_id = row["id"] if row else None
            return created, report_id
        finally:
            cursor.close()


def ensure_automatic_reports(reference_date: date | None = None) -> dict[str, bool]:
    """Automatically generate due Weekly (Monday) and Monthly (1st of month) reports without duplicates."""
    ref = reference_date or date.today()
    settings_row = fetch_one(
        "SELECT setting_value FROM system_settings WHERE setting_key = 'auto_reports_enabled'"
    )
    if settings_row and settings_row["setting_value"] != "1":
        return {"weekly_created": False, "monthly_created": False}

    # Weekly schedule: on or after the 1st day of the week (Monday), ensure the completed week is archived
    w_start, w_end = get_completed_week_range(ref)
    weekly_created, _ = save_report_if_missing("Weekly", w_start, w_end, generated_by="Auto-Scheduler")

    # Monthly schedule: on or after the 1st day of the month, ensure the completed month is archived
    m_start, m_end = get_completed_month_range(ref)
    monthly_created, _ = save_report_if_missing("Monthly", m_start, m_end, generated_by="Auto-Scheduler")

    return {"weekly_created": weekly_created, "monthly_created": monthly_created}


def list_saved_reports(report_type: str = "ALL") -> list[dict[str, Any]]:
    """Return previously generated reports stored in MySQL."""
    if report_type in {"Weekly", "Monthly"}:
        return fetch_all(
            """
            SELECT id, report_code, report_type, period_start, period_end,
                   generated_by, created_at
            FROM reports
            WHERE report_type = %s
            ORDER BY period_start DESC, created_at DESC
            """,
            (report_type,),
        )
    return fetch_all(
        """
        SELECT id, report_code, report_type, period_start, period_end,
               generated_by, created_at
        FROM reports
        ORDER BY created_at DESC, period_start DESC
        """
    )


def get_saved_report_detail(report_id: int) -> dict[str, Any] | None:
    """Load full saved report payload and CSV from MySQL."""
    row = fetch_one("SELECT * FROM reports WHERE id = %s", (report_id,))
    if not row:
        return None
    row["payload"] = json.loads(row["summary_json"])
    return row
