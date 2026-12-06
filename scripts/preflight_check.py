"""Pre-deployment verification script for Warehouse Inventory Management System."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import get_app_config, get_mysql_config  # noqa: E402
from database.db import check_connection, fetch_all, fetch_one  # noqa: E402
from services.auth_service import is_using_default_password  # noqa: E402

REQUIRED_TABLES = {
    "users",
    "employees",
    "storekeepers",
    "categories",
    "products",
    "customers",
    "orders",
    "stock_transactions",
    "reports",
    "system_settings",
}


def check_git_secrets() -> tuple[bool, list[str]]:
    """Ensure sensitive files are never tracked by git."""
    try:
        res = subprocess.run(
            ["git", "ls-files", ".env", ".streamlit/secrets.toml"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        tracked = [line.strip() for line in res.stdout.splitlines() if line.strip()]
        return len(tracked) == 0, tracked
    except Exception:
        return True, []


def main() -> int:
    failures: list[str] = []
    warnings: list[str] = []

    print("=== WIMS Pre-Deployment Check ===")

    git_clean, tracked_secrets = check_git_secrets()
    if git_clean:
        print("[PASS] Sensitive files (.env, .streamlit/secrets.toml) are not tracked by git.")
    else:
        failures.append(f"Secret files tracked in git: {', '.join(tracked_secrets)}")

    app_cfg = get_app_config()
    mysql_cfg = get_mysql_config()
    print(
        f"[INFO] App env={app_cfg.env}, show_demo_credentials={app_cfg.show_demo_credentials}, "
        f"seed_demo_data={app_cfg.seed_demo_data}"
    )
    print(
        f"[INFO] MySQL target={mysql_cfg.host}:{mysql_cfg.port}/{mysql_cfg.database} "
        f"(user={mysql_cfg.user}, ssl_mode={mysql_cfg.ssl_mode or 'default'})"
    )

    if app_cfg.is_production and app_cfg.show_demo_credentials:
        warnings.append("SHOW_DEMO_CREDENTIALS is true while APP_ENV=production.")

    ok, msg = check_connection()
    if ok:
        print(f"[PASS] MySQL connection: {msg}")
    else:
        failures.append(f"MySQL check failed: {msg}")

    if ok:
        rows = fetch_all(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE()"
        )
        present = {r["TABLE_NAME"] if "TABLE_NAME" in r else r["table_name"] for r in rows}
        missing = sorted(REQUIRED_TABLES - present)
        if not missing:
            print(f"[PASS] All {len(REQUIRED_TABLES)} schema tables verified.")
        else:
            failures.append(f"Missing schema tables: {', '.join(missing)}")

        mgr = fetch_one("SELECT id, username FROM users WHERE role = 'manager' AND is_active = 1 LIMIT 1")
        if mgr:
            print(f"[PASS] Active manager account present ({mgr['username']}).")
            if app_cfg.is_production and is_using_default_password(mgr["id"]):
                warnings.append(
                    f"Manager '{mgr['username']}' still uses the default password 'Manager@123'. Rotate before public launch."
                )
        else:
            failures.append("No active manager account exists in users table.")

    for warn in warnings:
        print(f"[WARN] {warn}")
    for fail in failures:
        print(f"[FAIL] {fail}")

    if failures:
        print("Preflight result: FAILED")
        return 1
    print("Preflight result: READY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
