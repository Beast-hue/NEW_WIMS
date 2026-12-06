"""Functional test suite covering paper test cases T01-T10 and extended WIMS requirements."""

from __future__ import annotations

import os
import unittest
from datetime import date, timedelta

from config import get_app_config, get_mysql_config
from database.db import fetch_one, reset_pool
from database.seed import seed_database
from services.auth_service import (
    AuthenticationError,
    AuthorizationError,
    authenticate_user,
    change_own_password,
    has_permission,
    logout_user,
)
from services.inventory_service import (
    ValidationError,
    compute_stock_status,
    create_product,
    delete_product,
    list_categories,
    list_products,
    update_product,
)
from services.report_service import (
    build_monthly_report_payload,
    build_weekly_report_payload,
    ensure_automatic_reports,
    export_report_csv,
    export_report_pdf,
    save_report_if_missing,
)
from services.transaction_service import (
    InsufficientStockError,
    create_order,
    list_customers,
    list_stock_transactions,
    record_stock_movement,
    update_order_status,
)
from services.user_service import (
    create_employee_account,
    create_storekeeper_account,
    generate_next_employee_code,
    reset_user_password,
    set_user_active_status,
)


class WarehouseIMSFunctionalTests(unittest.TestCase):
    """End-to-end tests against a dedicated MySQL test database."""

    @classmethod
    def setUpClass(cls) -> None:
        os.environ["MYSQL_DATABASE"] = os.getenv("TEST_MYSQL_DATABASE", "warehouse_ims_test")
        reset_pool()
        seed_database(force_demo_data=True)
        cls.manager = authenticate_user("manager", "manager", "Manager@123")
        cls.categories = list_categories()
        cls.category_id = cls.categories[0]["id"]

    def test_t01_valid_logins_all_roles(self) -> None:
        mgr = authenticate_user("manager", "manager", "Manager@123")
        self.assertEqual(mgr["role"], "manager")

        emp = authenticate_user("employee", "EMP-1001", "Employee@123")
        self.assertEqual(emp["role"], "employee")
        self.assertEqual(emp["employee_code"], "EMP-1001")

        stk = authenticate_user("storekeeper", "storekeeper1", "Storekeeper@123")
        self.assertEqual(stk["role"], "storekeeper")
        logout_user(emp["user_id"])
        logout_user(stk["user_id"])

    def test_t02_invalid_credentials_rejected(self) -> None:
        with self.assertRaises(AuthenticationError):
            authenticate_user("manager", "manager", "WrongPassword!")
        with self.assertRaises(AuthenticationError):
            authenticate_user("employee", "EMP-9999", "Employee@123")
        with self.assertRaises(AuthenticationError):
            authenticate_user("storekeeper", "manager", "Manager@123")

    def test_t03_and_t04_unique_and_duplicate_sku(self) -> None:
        sku = "TEST-SKU-001"
        existing = fetch_one("SELECT id FROM products WHERE sku = %s", (sku,))
        if existing:
            delete_product(existing["id"])

        pid = create_product(
            sku=sku,
            name="Test Barcode Label Roll",
            category_id=self.category_id,
            description="Functional test SKU",
            quantity=15,
            unit_of_measurement="rolls",
            reorder_level=5,
            warehouse_location="Zone T - Rack 1",
            unit_price=18.50,
            created_by_user_id=None,
        )
        self.assertGreater(pid, 0)
        found = [p for p in list_products(search=sku) if p["sku"] == sku]
        self.assertEqual(len(found), 1)

        with self.assertRaises(ValidationError):
            create_product(
                sku=sku,
                name="Duplicate SKU Product",
                category_id=self.category_id,
                description="Should fail",
                quantity=5,
                unit_of_measurement="pcs",
                reorder_level=2,
                warehouse_location="Zone T - Rack 2",
                unit_price=10.0,
            )
        delete_product(pid)

    def test_t05_t06_t07_stock_in_out_negative_guard_and_low_stock(self) -> None:
        sku = "TEST-SKU-TX-002"
        existing = fetch_one("SELECT id FROM products WHERE sku = %s", (sku,))
        if not existing:
            pid = create_product(
                sku=sku,
                name="Test Pallet Sensor",
                category_id=self.category_id,
                description="Tx test item",
                quantity=10,
                unit_of_measurement="pcs",
                reorder_level=12,
                warehouse_location="Zone T - Rack 3",
                unit_price=40.0,
            )
        else:
            pid = existing["id"]
            update_product(
                pid, sku, "Test Pallet Sensor", self.category_id, "Tx test item", 10, "pcs", 12, "Zone T - Rack 3", 40.0
            )

        # T07: qty <= reorder_level => LOW
        self.assertEqual(compute_stock_status(10, 12), "LOW")
        self.assertEqual(compute_stock_status(12, 12), "LOW")

        # T05: Stock IN updates quantity and history
        in_res = record_stock_movement(pid, "IN", 20, self.manager["user_id"], notes="Unit test IN")
        self.assertEqual(in_res["new_quantity"], 30)
        history = list_stock_transactions(product_id=pid, limit=5)
        self.assertTrue(any(tx["id"] == in_res["transaction_id"] for tx in history))

        # T06: Stock OUT > available quantity rejected
        with self.assertRaises(InsufficientStockError):
            record_stock_movement(pid, "OUT", 999, self.manager["user_id"], notes="Excessive OUT")

        after = fetch_one("SELECT quantity FROM products WHERE id = %s", (pid,))
        self.assertEqual(after["quantity"], 30)

    def test_t08_order_creation_and_completion(self) -> None:
        customers = list_customers()
        products = list_products()
        target_prod = next(p for p in products if p["quantity"] >= 10)
        start_qty = target_prod["quantity"]

        order_res = create_order(
            customer_id=customers[0]["id"],
            product_id=target_prod["id"],
            order_quantity=2,
            order_status="Pending",
            assigned_employee_id=None,
            transaction_type="Stock OUT",
            performed_by_user_id=self.manager["user_id"],
            notes="Automated test order",
        )
        # Pending order must not deduct stock yet
        mid = fetch_one("SELECT quantity FROM products WHERE id = %s", (target_prod["id"],))
        self.assertEqual(mid["quantity"], start_qty)

        upd = update_order_status(order_res["order_id"], "Completed", self.manager["user_id"])
        self.assertTrue(upd["stock_updated"])
        after = fetch_one("SELECT quantity FROM products WHERE id = %s", (target_prod["id"],))
        self.assertEqual(after["quantity"], start_qty - 2)

    def test_t09_reports_csv_pdf_and_no_duplicates(self) -> None:
        end_d = date.today()
        start_d = end_d - timedelta(days=6)
        w_payload = build_weekly_report_payload(start_d, end_d)
        csv_data = export_report_csv(w_payload)
        self.assertIn("Weekly Stock IN", csv_data)
        pdf_bytes = export_report_pdf(w_payload, generated_by="test_runner")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))

        m_payload = build_monthly_report_payload(end_d.replace(day=1), end_d)
        m_pdf = export_report_pdf(m_payload, generated_by="test_runner")
        self.assertTrue(m_pdf.startswith(b"%PDF-1.4"))

        created1, rep_id1 = save_report_if_missing("Weekly", start_d, end_d, "test")
        created2, rep_id2 = save_report_if_missing("Weekly", start_d, end_d, "test")
        self.assertEqual(rep_id1, rep_id2)
        self.assertFalse(created2)
        ensure_automatic_reports()

    def test_t10_rbac_and_manager_user_management(self) -> None:
        emp = authenticate_user("employee", "EMP-1001", "Employee@123")
        stk = authenticate_user("storekeeper", "storekeeper1", "Storekeeper@123")
        self.assertFalse(has_permission(emp, "manage_users"))
        self.assertFalse(has_permission(stk, "manage_users"))

        new_code = generate_next_employee_code()
        with self.assertRaises(AuthorizationError):
            create_employee_account(stk, new_code, "Unauthorized", "Secret@123")

        uid = create_employee_account(
            self.manager,
            new_code,
            "Test Created Employee",
            "TempPass@123",
            department="QA",
            designation="Tester",
        )
        new_emp = authenticate_user("employee", new_code, "TempPass@123")
        self.assertEqual(new_emp["employee_code"], new_code)

        # Deactivate blocks login
        set_user_active_status(self.manager, uid, False)
        with self.assertRaises(AuthenticationError):
            authenticate_user("employee", new_code, "TempPass@123")

        # Reactivate + reset password
        set_user_active_status(self.manager, uid, True)
        reset_user_password(self.manager, uid, "NewPass@456")
        reactivated = authenticate_user("employee", new_code, "NewPass@456")
        self.assertEqual(reactivated["user_id"], uid)
        logout_user(uid)

        # Storekeeper creation blocked for employees
        with self.assertRaises(AuthorizationError):
            create_storekeeper_account(emp, "unauth_stk", "STK-9999", "Unauth", "Secret@123")

    def test_t11_cloud_config_ssl_and_self_password_change(self) -> None:
        # Verify test DB override won over .env
        db_row = fetch_one("SELECT DATABASE() AS db_name")
        self.assertEqual(db_row["db_name"], os.environ["MYSQL_DATABASE"])

        # Verify MYSQL_URL + inline SSL CA + production defaults
        saved_env = {
            k: os.environ.get(k)
            for k in ("MYSQL_URL", "MYSQL_DATABASE", "MYSQL_SSL_CA", "APP_ENV", "SHOW_DEMO_CREDENTIALS")
        }
        try:
            os.environ.pop("MYSQL_DATABASE", None)
            os.environ["MYSQL_URL"] = "mysql://clouduser:p%40ss@db.example.com:3307/prod_wims?ssl-mode=VERIFY_CA"
            os.environ["MYSQL_SSL_CA"] = "-----BEGIN CERTIFICATE-----\nTESTCERT\n-----END CERTIFICATE-----"
            os.environ["APP_ENV"] = "production"
            os.environ.pop("SHOW_DEMO_CREDENTIALS", None)

            cfg = get_mysql_config()
            self.assertEqual(cfg.host, "db.example.com")
            self.assertEqual(cfg.port, 3307)
            self.assertEqual(cfg.user, "clouduser")
            self.assertEqual(cfg.password, "p@ss")
            self.assertEqual(cfg.database, "prod_wims")
            kwargs = cfg.connect_kwargs()
            self.assertTrue(kwargs["ssl_verify_cert"])
            self.assertFalse(kwargs["ssl_disabled"])
            self.assertTrue(os.path.exists(kwargs["ssl_ca"]))

            app_cfg = get_app_config()
            self.assertTrue(app_cfg.is_production)
            self.assertFalse(app_cfg.show_demo_credentials)
        finally:
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

        # Verify self-service password change and validation
        with self.assertRaises(AuthenticationError):
            change_own_password(self.manager["user_id"], "WrongOldPw!", "BetterPass@1")
        change_own_password(self.manager["user_id"], "Manager@123", "UpdatedMgr@123")
        mgr_new = authenticate_user("manager", "manager", "UpdatedMgr@123")
        self.assertEqual(mgr_new["user_id"], self.manager["user_id"])
        change_own_password(self.manager["user_id"], "UpdatedMgr@123", "Manager@123")


if __name__ == "__main__":
    unittest.main()
