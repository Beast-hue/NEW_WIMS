"""Idempotent database initialization and realistic starter seed data."""

from __future__ import annotations

from datetime import datetime, timedelta

from config import get_app_config
from database.db import fetch_one, get_connection, initialize_database
from utils.security import hash_password

DEFAULT_SETTINGS = {
    "low_stock_rule": "lte_reorder",
    "medium_multiplier": "2.0",
    "medium_min_buffer": "5",
    "auto_reports_enabled": "1",
}


def seed_database(force_demo_data: bool | None = None) -> None:
    """Create schema tables, default settings, initial manager, and optional starter warehouse data."""
    app_cfg = get_app_config()
    seed_demo = app_cfg.seed_demo_data if force_demo_data is None else bool(force_demo_data)
    initialize_database()

    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            for key, value in DEFAULT_SETTINGS.items():
                cursor.execute(
                    """
                    INSERT INTO system_settings (setting_key, setting_value)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE setting_key = setting_key
                    """,
                    (key, value),
                )

            # Ensure initial Manager account exists
            cursor.execute("SELECT id FROM users WHERE role = 'manager' LIMIT 1")
            manager_row = cursor.fetchone()
            if not manager_row:
                cursor.execute(
                    """
                    INSERT INTO users (username, full_name, email, password_hash, role, is_active, is_online)
                    VALUES (%s, %s, %s, %s, 'manager', 1, 0)
                    """,
                    (
                        app_cfg.initial_manager_username,
                        app_cfg.initial_manager_name,
                        app_cfg.initial_manager_email,
                        hash_password(app_cfg.initial_manager_password),
                    ),
                )
                manager_user_id = cursor.lastrowid
            else:
                manager_user_id = manager_row["id"]

            if not seed_demo:
                conn.commit()
                return

            # Seed sample employees & storekeepers if none exist
            cursor.execute("SELECT COUNT(*) AS cnt FROM employees")
            emp_count = cursor.fetchone()["cnt"]
            employee_ids: list[int] = []
            if emp_count == 0:
                sample_employees = [
                    (
                        "EMP-1001",
                        "Bhavna Kulkarni",
                        "bhavna.kulkarni@warehouse-ims.local",
                        "Employee@123",
                        "Inbound & Dispatch",
                        "Senior Inventory Executive",
                        "+91-98230-11001",
                        1,
                        1,
                        1,
                    ),
                    (
                        "EMP-1002",
                        "Mohnish Bhangale",
                        "mohnish.bhangale@warehouse-ims.local",
                        "Employee@123",
                        "Order Fulfillment",
                        "Order Coordinator",
                        "+91-98230-11002",
                        1,
                        1,
                        1,
                    ),
                ]
                for (
                    emp_code,
                    full_name,
                    email,
                    raw_pw,
                    dept,
                    desig,
                    phone,
                    can_inv,
                    can_ord,
                    can_rep,
                ) in sample_employees:
                    cursor.execute(
                        """
                        INSERT INTO users (username, full_name, email, password_hash, role, is_active, is_online)
                        VALUES (%s, %s, %s, %s, 'employee', 1, 0)
                        """,
                        (emp_code, full_name, email, hash_password(raw_pw)),
                    )
                    uid = cursor.lastrowid
                    cursor.execute(
                        """
                        INSERT INTO employees (
                            user_id, employee_code, full_name, department, designation,
                            phone, email, can_manage_inventory, can_manage_orders, can_view_reports
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (uid, emp_code, full_name, dept, desig, phone, email, can_inv, can_ord, can_rep),
                    )
                    employee_ids.append(cursor.lastrowid)
            else:
                cursor.execute("SELECT id FROM employees ORDER BY id")
                employee_ids = [row["id"] for row in cursor.fetchall()]

            cursor.execute("SELECT COUNT(*) AS cnt FROM storekeepers")
            if cursor.fetchone()["cnt"] == 0:
                sample_storekeepers = [
                    (
                        "storekeeper1",
                        "STK-2001",
                        "Dhanshree Kuwar",
                        "dhanshree.kuwar@warehouse-ims.local",
                        "Storekeeper@123",
                        "Zone A & Cold Storage",
                        "Morning Shift",
                        "+91-98230-22001",
                    ),
                    (
                        "storekeeper2",
                        "STK-2002",
                        "Rohan Patil",
                        "rohan.patil@warehouse-ims.local",
                        "Storekeeper@123",
                        "Zone B & Heavy Racks",
                        "Evening Shift",
                        "+91-98230-22002",
                    ),
                ]
                for uname, stk_code, full_name, email, raw_pw, zone, shift, phone in sample_storekeepers:
                    cursor.execute(
                        """
                        INSERT INTO users (username, full_name, email, password_hash, role, is_active, is_online)
                        VALUES (%s, %s, %s, %s, 'storekeeper', 1, 0)
                        """,
                        (uname, full_name, email, hash_password(raw_pw)),
                    )
                    uid = cursor.lastrowid
                    cursor.execute(
                        """
                        INSERT INTO storekeepers (
                            user_id, storekeeper_code, full_name, assigned_zone, shift, phone, email
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (uid, stk_code, full_name, zone, shift, phone, email),
                    )

            # Seed categories
            cursor.execute("SELECT COUNT(*) AS cnt FROM categories")
            if cursor.fetchone()["cnt"] == 0:
                categories = [
                    ("Electronics & Sensors", "Industrial sensors, barcode scanners, and electronic modules"),
                    ("Packaging Materials", "Corrugated boxes, stretch film, and shipping labels"),
                    ("Safety Equipment", "Helmets, high-visibility vests, and industrial gloves"),
                    ("Hardware & Fasteners", "Steel bolts, brackets, and rack assembly hardware"),
                    ("Electrical Components", "Industrial cables, circuit breakers, and power units"),
                ]
                for name, desc in categories:
                    cursor.execute(
                        "INSERT INTO categories (name, description) VALUES (%s, %s)",
                        (name, desc),
                    )

            cursor.execute("SELECT id, name FROM categories")
            cat_map = {row["name"]: row["id"] for row in cursor.fetchall()}

            # Seed products (covering LOW, MEDIUM, and HIGH stock levels)
            cursor.execute("SELECT COUNT(*) AS cnt FROM products")
            if cursor.fetchone()["cnt"] == 0:
                products = [
                    ("SKU-EL-101", "Wireless Barcode Scanner Pro", "Electronics & Sensors", "2D handheld wireless scanner with USB cradle", 8, "pcs", 12, "Zone A - Rack 01", 89.50),
                    ("SKU-EL-102", "RFID Pallet Tag Pack (50ct)", "Electronics & Sensors", "UHF passive adhesive RFID labels", 22, "packs", 15, "Zone A - Rack 02", 45.00),
                    ("SKU-PK-201", "Heavy Duty Corrugated Box 18x14x12", "Packaging Materials", "Double-wall corrugated shipping cartons", 180, "pcs", 50, "Zone B - Bay 04", 2.40),
                    ("SKU-PK-202", "Industrial Stretch Wrap Roll", "Packaging Materials", "18-inch 80-gauge pallet stretch film", 14, "rolls", 15, "Zone B - Bay 05", 19.75),
                    ("SKU-SF-301", "ANSI Class 2 Safety Vest", "Safety Equipment", "Reflective breathable warehouse safety vest", 42, "pcs", 20, "Zone C - Bin 11", 12.00),
                    ("SKU-SF-302", "Cut-Resistant Work Gloves", "Safety Equipment", "Level-5 nitrile-coated grip gloves", 95, "pairs", 30, "Zone C - Bin 12", 7.80),
                    ("SKU-HW-401", "Galvanized Rack Anchor Bolt M12", "Hardware & Fasteners", "Heavy-duty expansion anchor bolts", 36, "boxes", 25, "Zone D - Shelf 03", 24.50),
                    ("SKU-HW-402", "Pallet Rack Safety Locking Pin", "Hardware & Fasteners", "Universal J-bolt beam safety clips", 110, "packs", 25, "Zone D - Shelf 04", 11.25),
                    ("SKU-EC-501", "3-Phase Industrial Power Cord 10m", "Electrical Components", "Heavy-duty shielded warehouse extension cable", 6, "pcs", 10, "Zone A - Rack 08", 64.00),
                    ("SKU-EC-502", "DIN Rail Surge Protector 40kA", "Electrical Components", "Modular panel surge protection device", 28, "pcs", 12, "Zone A - Rack 09", 52.00),
                ]
                for sku, name, cat_name, desc, qty, uom, reorder, loc, price in products:
                    cursor.execute(
                        """
                        INSERT INTO products (
                            sku, name, category_id, description, quantity,
                            unit_of_measurement, reorder_level, warehouse_location, unit_price
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (sku, name, cat_map[cat_name], desc, qty, uom, reorder, loc, price),
                    )

            cursor.execute("SELECT id, sku, quantity FROM products ORDER BY id")
            prod_rows = cursor.fetchall()

            # Seed customers
            cursor.execute("SELECT COUNT(*) AS cnt FROM customers")
            if cursor.fetchone()["cnt"] == 0:
                customers = [
                    ("CUST-001", "Apex Retail Logistics", "procurement@apexretail.com", "+91-98111-40001", "Plot 14, MIDC Logistics Park, Pune"),
                    ("CUST-002", "Sahyadri Manufacturing Co.", "supply@sahyadrimfg.in", "+91-98111-40002", "Sector 7, Nashik Industrial Estate"),
                    ("CUST-003", "MetroHub Fulfillment Center", "ops@metrohub.in", "+91-98111-40003", "Bhiwandi Warehousing Corridor, Thane"),
                    ("CUST-004", "Khandesh Agro Distributors", "orders@khandeshagro.com", "+91-98111-40004", "NH-6 Freight Terminal, Dhule"),
                ]
                for ccode, cname, email, phone, addr in customers:
                    cursor.execute(
                        """
                        INSERT INTO customers (customer_code, name, email, phone, address)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (ccode, cname, email, phone, addr),
                    )

            cursor.execute("SELECT id, name FROM customers ORDER BY id")
            cust_rows = cursor.fetchall()

            # Seed historical stock transactions and orders spanning current & past months
            cursor.execute("SELECT COUNT(*) AS cnt FROM orders")
            if cursor.fetchone()["cnt"] == 0 and prod_rows and cust_rows:
                now = datetime.now()
                sample_orders = [
                    ("ORD-2026-0001", cust_rows[0]["id"], prod_rows[2]["id"], 40, now - timedelta(days=28), "Completed", employee_ids[0] if employee_ids else None, "Stock OUT", cust_rows[0]["name"], "Monthly bulk carton dispatch", 1),
                    ("ORD-2026-0002", cust_rows[1]["id"], prod_rows[5]["id"], 25, now - timedelta(days=19), "Completed", employee_ids[1] if len(employee_ids) > 1 else None, "Stock OUT", cust_rows[1]["name"], "Plant safety restock", 1),
                    ("ORD-2026-0003", None, prod_rows[0]["id"], 15, now - timedelta(days=12), "Completed", employee_ids[0] if employee_ids else None, "Stock IN", "Zebra Tech Suppliers", "Inbound scanner replenishment", 1),
                    ("ORD-2026-0004", cust_rows[2]["id"], prod_rows[7]["id"], 20, now - timedelta(days=5), "Processing", employee_ids[1] if len(employee_ids) > 1 else None, "Stock OUT", cust_rows[2]["name"], "Rack expansion order", 0),
                    ("ORD-2026-0005", cust_rows[3]["id"], prod_rows[4]["id"], 12, now - timedelta(days=2), "Pending", employee_ids[0] if employee_ids else None, "Stock OUT", cust_rows[3]["name"], "Standard dispatch pending pick", 0),
                    ("ORD-2026-0006", cust_rows[0]["id"], prod_rows[8]["id"], 4, now - timedelta(days=9), "Cancelled", employee_ids[1] if len(employee_ids) > 1 else None, "Stock OUT", cust_rows[0]["name"], "Customer cancelled before dispatch", 0),
                ]
                for (
                    ocode,
                    cid,
                    pid,
                    qty,
                    odate,
                    status,
                    emp_id,
                    ttype,
                    counterparty,
                    notes,
                    applied,
                ) in sample_orders:
                    cursor.execute(
                        """
                        INSERT INTO orders (
                            order_code, customer_id, product_id, order_quantity, order_date,
                            order_status, assigned_employee_id, transaction_type,
                            counterparty_name, notes, stock_applied, created_by_user_id
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (ocode, cid, pid, qty, odate, status, emp_id, ttype, counterparty, notes, applied, manager_user_id),
                    )

            cursor.execute("SELECT COUNT(*) AS cnt FROM stock_transactions")
            if cursor.fetchone()["cnt"] == 0 and prod_rows:
                now = datetime.now()
                sample_txs = [
                    (prod_rows[2]["id"], "IN", 100, 120, 220, manager_user_id, "Supplier carton intake", now - timedelta(days=34)),
                    (prod_rows[2]["id"], "OUT", 40, 220, 180, manager_user_id, "Fulfilled ORD-2026-0001", now - timedelta(days=28)),
                    (prod_rows[5]["id"], "IN", 60, 60, 120, manager_user_id, "Safety gloves restock", now - timedelta(days=22)),
                    (prod_rows[5]["id"], "OUT", 25, 120, 95, manager_user_id, "Fulfilled ORD-2026-0002", now - timedelta(days=19)),
                    (prod_rows[0]["id"], "IN", 15, 5, 20, manager_user_id, "Inbound scanner shipment", now - timedelta(days=12)),
                    (prod_rows[0]["id"], "OUT", 12, 20, 8, manager_user_id, "Issued scanners to outbound dock", now - timedelta(days=4)),
                    (prod_rows[3]["id"], "IN", 20, 4, 24, manager_user_id, "Stretch film intake", now - timedelta(days=6)),
                    (prod_rows[3]["id"], "OUT", 10, 24, 14, manager_user_id, "Pallet wrapping consumption", now - timedelta(days=1)),
                    (prod_rows[9]["id"], "IN", 16, 12, 28, manager_user_id, "Electrical restock", now - timedelta(days=2)),
                ]
                for pid, ttype, qty, prev_q, new_q, uid, notes, ts in sample_txs:
                    cursor.execute(
                        """
                        INSERT INTO stock_transactions (
                            product_id, transaction_type, quantity, previous_quantity,
                            new_quantity, performed_by_user_id, notes, transaction_timestamp
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (pid, ttype, qty, prev_q, new_q, uid, notes, ts),
                    )

            conn.commit()
        finally:
            cursor.close()


def is_database_seeded() -> bool:
    """Return True when users table already has at least one manager."""
    try:
        row = fetch_one("SELECT id FROM users WHERE role = 'manager' LIMIT 1")
        return row is not None
    except Exception:
        return False
