"""Manager-only user, employee, storekeeper, and online-status management."""

from __future__ import annotations

from typing import Any

from mysql.connector import IntegrityError

from config import get_session_timeout_minutes
from database.db import execute_write, fetch_all, fetch_one, get_connection
from services.auth_service import require_role
from services.inventory_service import ValidationError
from utils.security import hash_password, validate_password_strength


def _is_effectively_online(row: dict[str, Any]) -> bool:
    """Return True if user is marked online and active within the session window."""
    return bool(row.get("effective_online", 0))


def generate_next_employee_code() -> str:
    """Generate the next unique Employee ID in EMP-XXXX format."""
    rows = fetch_all("SELECT employee_code FROM employees")
    max_num = 1000
    for row in rows:
        code = str(row.get("employee_code") or "")
        if code.startswith("EMP-") and code[4:].isdigit():
            max_num = max(max_num, int(code[4:]))
    candidate = f"EMP-{max_num + 1}"
    while fetch_one("SELECT id FROM employees WHERE employee_code = %s", (candidate,)):
        max_num += 1
        candidate = f"EMP-{max_num + 1}"
    return candidate


def generate_next_storekeeper_credentials() -> tuple[str, str]:
    """Generate the next unique storekeeper username and STK-XXXX code."""
    rows = fetch_all("SELECT s.storekeeper_code, u.username FROM storekeepers s JOIN users u ON u.id = s.user_id")
    max_num = 2000
    idx = 1
    for row in rows:
        code = str(row.get("storekeeper_code") or "")
        if code.startswith("STK-") and code[4:].isdigit():
            max_num = max(max_num, int(code[4:]))
        uname = str(row.get("username") or "")
        if uname.startswith("storekeeper") and uname[11:].isdigit():
            idx = max(idx, int(uname[11:]))

    stk_code = f"STK-{max_num + 1}"
    while fetch_one("SELECT id FROM storekeepers WHERE storekeeper_code = %s", (stk_code,)):
        max_num += 1
        stk_code = f"STK-{max_num + 1}"

    uname = f"storekeeper{idx + 1}"
    while fetch_one("SELECT id FROM users WHERE username = %s", (uname,)):
        idx += 1
        uname = f"storekeeper{idx + 1}"
    return uname, stk_code


def list_employees() -> list[dict[str, Any]]:
    """List all employees with account status, online status, and permissions."""
    timeout = get_session_timeout_minutes()
    return fetch_all(
        """
        SELECT e.id AS employee_id, e.user_id, e.employee_code, e.full_name,
               e.department, e.designation, e.phone, e.email,
               e.can_manage_inventory, e.can_manage_orders, e.can_view_reports,
               u.username, u.is_active, u.last_login_at, u.last_seen_at,
               CASE
                   WHEN u.is_online = 1 AND u.is_active = 1
                        AND u.last_seen_at >= DATE_SUB(NOW(), INTERVAL %s MINUTE)
                   THEN 1 ELSE 0
               END AS effective_online
        FROM employees e
        JOIN users u ON u.id = e.user_id
        ORDER BY e.employee_code ASC
        """,
        (timeout,),
    )


def list_employees_for_assignment() -> list[dict[str, Any]]:
    """Return active employees for order assignment dropdowns."""
    return fetch_all(
        """
        SELECT e.id AS employee_id, e.employee_code, e.full_name
        FROM employees e
        JOIN users u ON u.id = e.user_id
        WHERE u.is_active = 1
        ORDER BY e.full_name ASC
        """
    )


def list_storekeepers() -> list[dict[str, Any]]:
    """List all storekeepers with account status and online status."""
    timeout = get_session_timeout_minutes()
    return fetch_all(
        """
        SELECT s.id AS storekeeper_id, s.user_id, s.storekeeper_code, s.full_name,
               s.assigned_zone, s.shift, s.phone, s.email,
               u.username, u.is_active, u.last_login_at, u.last_seen_at,
               CASE
                   WHEN u.is_online = 1 AND u.is_active = 1
                        AND u.last_seen_at >= DATE_SUB(NOW(), INTERVAL %s MINUTE)
                   THEN 1 ELSE 0
               END AS effective_online
        FROM storekeepers s
        JOIN users u ON u.id = s.user_id
        ORDER BY s.storekeeper_code ASC
        """,
        (timeout,),
    )


def list_online_users() -> list[dict[str, Any]]:
    """List all users with their live online/offline status."""
    timeout = get_session_timeout_minutes()
    return fetch_all(
        """
        SELECT u.id AS user_id, u.username, u.full_name, u.role, u.is_active,
               u.last_login_at, u.last_seen_at,
               COALESCE(e.employee_code, s.storekeeper_code, 'MGR') AS staff_code,
               CASE
                   WHEN u.is_online = 1 AND u.is_active = 1
                        AND u.last_seen_at >= DATE_SUB(NOW(), INTERVAL %s MINUTE)
                   THEN 1 ELSE 0
               END AS effective_online
        FROM users u
        LEFT JOIN employees e ON e.user_id = u.id
        LEFT JOIN storekeepers s ON s.user_id = u.id
        ORDER BY effective_online DESC, u.role ASC, u.full_name ASC
        """,
        (timeout,),
    )


def create_employee_account(
    caller: dict[str, Any],
    employee_code: str,
    full_name: str,
    password: str,
    department: str = "Operations",
    designation: str = "Inventory Associate",
    email: str = "",
    phone: str = "",
    can_manage_inventory: bool = True,
    can_manage_orders: bool = True,
    can_view_reports: bool = True,
) -> int:
    """Create a new employee account (Manager only)."""
    require_role(caller, {"manager"})
    clean_code = employee_code.strip().upper()
    clean_name = full_name.strip()
    if not clean_code:
        raise ValidationError("Employee ID is required.")
    if not clean_name:
        raise ValidationError("Employee full name is required.")
    ok, msg = validate_password_strength(password)
    if not ok:
        raise ValidationError(msg)

    if fetch_one(
        "SELECT id FROM employees WHERE UPPER(employee_code) = UPPER(%s)",
        (clean_code,),
    ) or fetch_one(
        "SELECT id FROM users WHERE UPPER(username) = UPPER(%s)",
        (clean_code,),
    ):
        raise ValidationError(f"Employee ID '{clean_code}' already exists.")

    pw_hash = hash_password(password)
    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO users (username, full_name, email, password_hash, role, is_active, is_online)
                VALUES (%s, %s, %s, %s, 'employee', 1, 0)
                """,
                (clean_code, clean_name, email.strip() or None, pw_hash),
            )
            user_id = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO employees (
                    user_id, employee_code, full_name, department, designation,
                    phone, email, can_manage_inventory, can_manage_orders, can_view_reports
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    clean_code,
                    clean_name,
                    department.strip() or "Operations",
                    designation.strip() or "Inventory Associate",
                    phone.strip() or None,
                    email.strip() or None,
                    1 if can_manage_inventory else 0,
                    1 if can_manage_orders else 0,
                    1 if can_view_reports else 0,
                ),
            )
            conn.commit()
            return user_id
        except IntegrityError as exc:
            conn.rollback()
            raise ValidationError(f"Duplicate Employee ID '{clean_code}': {exc}") from exc
        finally:
            cursor.close()


def create_storekeeper_account(
    caller: dict[str, Any],
    username: str,
    storekeeper_code: str,
    full_name: str,
    password: str,
    assigned_zone: str = "Zone A",
    shift: str = "Day Shift",
    email: str = "",
    phone: str = "",
) -> int:
    """Create a new storekeeper account (Manager only)."""
    require_role(caller, {"manager"})
    clean_uname = username.strip()
    clean_code = storekeeper_code.strip().upper()
    clean_name = full_name.strip()
    if not clean_uname:
        raise ValidationError("Storekeeper username is required.")
    if not clean_code:
        raise ValidationError("Storekeeper code is required.")
    if not clean_name:
        raise ValidationError("Storekeeper full name is required.")
    ok, msg = validate_password_strength(password)
    if not ok:
        raise ValidationError(msg)

    if fetch_one("SELECT id FROM users WHERE LOWER(username) = LOWER(%s)", (clean_uname,)):
        raise ValidationError(f"Username '{clean_uname}' already exists.")
    if fetch_one(
        "SELECT id FROM storekeepers WHERE UPPER(storekeeper_code) = UPPER(%s)",
        (clean_code,),
    ):
        raise ValidationError(f"Storekeeper code '{clean_code}' already exists.")

    pw_hash = hash_password(password)
    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO users (username, full_name, email, password_hash, role, is_active, is_online)
                VALUES (%s, %s, %s, %s, 'storekeeper', 1, 0)
                """,
                (clean_uname, clean_name, email.strip() or None, pw_hash),
            )
            user_id = cursor.lastrowid
            cursor.execute(
                """
                INSERT INTO storekeepers (
                    user_id, storekeeper_code, full_name, assigned_zone, shift, phone, email
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    clean_code,
                    clean_name,
                    assigned_zone.strip() or "Zone A",
                    shift.strip() or "Day Shift",
                    phone.strip() or None,
                    email.strip() or None,
                ),
            )
            conn.commit()
            return user_id
        except IntegrityError as exc:
            conn.rollback()
            raise ValidationError(f"Duplicate username or storekeeper code: {exc}") from exc
        finally:
            cursor.close()


def update_employee_details(
    caller: dict[str, Any],
    user_id: int,
    full_name: str,
    department: str,
    designation: str,
    email: str,
    phone: str,
    can_manage_inventory: bool,
    can_manage_orders: bool,
    can_view_reports: bool,
) -> None:
    """Update employee profile and role permissions (Manager only)."""
    require_role(caller, {"manager"})
    clean_name = full_name.strip()
    if not clean_name:
        raise ValidationError("Full name is required.")

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE users SET full_name = %s, email = %s WHERE id = %s AND role = 'employee'",
                (clean_name, email.strip() or None, user_id),
            )
            cursor.execute(
                """
                UPDATE employees
                SET full_name = %s, department = %s, designation = %s,
                    phone = %s, email = %s,
                    can_manage_inventory = %s, can_manage_orders = %s, can_view_reports = %s
                WHERE user_id = %s
                """,
                (
                    clean_name,
                    department.strip() or "Operations",
                    designation.strip() or "Inventory Associate",
                    phone.strip() or None,
                    email.strip() or None,
                    1 if can_manage_inventory else 0,
                    1 if can_manage_orders else 0,
                    1 if can_view_reports else 0,
                    user_id,
                ),
            )
            conn.commit()
        finally:
            cursor.close()


def update_storekeeper_details(
    caller: dict[str, Any],
    user_id: int,
    full_name: str,
    assigned_zone: str,
    shift: str,
    email: str,
    phone: str,
) -> None:
    """Update storekeeper profile details (Manager only)."""
    require_role(caller, {"manager"})
    clean_name = full_name.strip()
    if not clean_name:
        raise ValidationError("Full name is required.")

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "UPDATE users SET full_name = %s, email = %s WHERE id = %s AND role = 'storekeeper'",
                (clean_name, email.strip() or None, user_id),
            )
            cursor.execute(
                """
                UPDATE storekeepers
                SET full_name = %s, assigned_zone = %s, shift = %s, phone = %s, email = %s
                WHERE user_id = %s
                """,
                (
                    clean_name,
                    assigned_zone.strip() or "Zone A",
                    shift.strip() or "Day Shift",
                    phone.strip() or None,
                    email.strip() or None,
                    user_id,
                ),
            )
            conn.commit()
        finally:
            cursor.close()


def reset_user_password(caller: dict[str, Any], user_id: int, new_password: str) -> None:
    """Reset any employee/storekeeper password (Manager only)."""
    require_role(caller, {"manager"})
    ok, msg = validate_password_strength(new_password)
    if not ok:
        raise ValidationError(msg)
    pw_hash = hash_password(new_password)
    execute_write("UPDATE users SET password_hash = %s WHERE id = %s", (pw_hash, user_id))


def set_user_active_status(caller: dict[str, Any], user_id: int, is_active: bool) -> None:
    """Activate or deactivate an employee/storekeeper account (Manager only)."""
    require_role(caller, {"manager"})
    if caller.get("user_id") == user_id and not is_active:
        raise ValidationError("You cannot deactivate your own active manager account.")
    execute_write(
        "UPDATE users SET is_active = %s, is_online = CASE WHEN %s = 0 THEN 0 ELSE is_online END WHERE id = %s",
        (1 if is_active else 0, 1 if is_active else 0, user_id),
    )
