"""Authentication, session tracking, and role-based access control."""

from __future__ import annotations

from typing import Any

from database.db import execute_write, fetch_one, get_connection
from utils.security import hash_password, validate_password_strength, verify_password


class AuthenticationError(ValueError):
    """Raised when login fails due to invalid credentials or inactive account."""


class AuthorizationError(PermissionError):
    """Raised when a user attempts an action outside their role permissions."""


def authenticate_user(role: str, identifier: str, password: str) -> dict[str, Any]:
    """Authenticate a Manager, Employee (via Employee ID), or Storekeeper."""
    clean_role = role.strip().lower()
    clean_id = identifier.strip()
    if clean_role not in {"manager", "employee", "storekeeper"}:
        raise AuthenticationError("Unsupported user role selected.")
    if not clean_id or not password:
        raise AuthenticationError("Please enter both your login ID/username and password.")

    if clean_role == "employee":
        row = fetch_one(
            """
            SELECT u.*, e.id AS employee_id, e.employee_code, e.department,
                   e.designation, e.phone AS role_phone, e.email AS role_email,
                   e.can_manage_inventory, e.can_manage_orders, e.can_view_reports
            FROM users u
            JOIN employees e ON e.user_id = u.id
            WHERE u.role = 'employee'
              AND (UPPER(e.employee_code) = UPPER(%s) OR UPPER(u.username) = UPPER(%s))
            LIMIT 1
            """,
            (clean_id, clean_id),
        )
    elif clean_role == "storekeeper":
        row = fetch_one(
            """
            SELECT u.*, s.id AS storekeeper_id, s.storekeeper_code, s.assigned_zone,
                   s.shift, s.phone AS role_phone, s.email AS role_email
            FROM users u
            JOIN storekeepers s ON s.user_id = u.id
            WHERE u.role = 'storekeeper' AND u.username = %s
            LIMIT 1
            """,
            (clean_id,),
        )
    else:
        row = fetch_one(
            """
            SELECT u.*
            FROM users u
            WHERE u.role = 'manager' AND u.username = %s
            LIMIT 1
            """,
            (clean_id,),
        )

    if not row or not verify_password(password, row["password_hash"]):
        raise AuthenticationError("Invalid credentials for the selected role.")

    if not bool(row["is_active"]):
        raise AuthenticationError(
            "Your account is currently deactivated. Please contact the warehouse manager."
        )

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                UPDATE users
                SET is_online = 1, last_login_at = NOW(), last_seen_at = NOW()
                WHERE id = %s
                """,
                (row["id"],),
            )
            conn.commit()
        finally:
            cursor.close()

    return {
        "user_id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "email": row.get("role_email") or row.get("email") or "",
        "role": row["role"],
        "employee_id": row.get("employee_id"),
        "employee_code": row.get("employee_code"),
        "storekeeper_id": row.get("storekeeper_id"),
        "storekeeper_code": row.get("storekeeper_code"),
        "department": row.get("department"),
        "designation": row.get("designation"),
        "assigned_zone": row.get("assigned_zone"),
        "shift": row.get("shift"),
        "phone": row.get("role_phone") or "",
        "can_manage_inventory": bool(row.get("can_manage_inventory", 1)),
        "can_manage_orders": bool(row.get("can_manage_orders", 1)),
        "can_view_reports": bool(row.get("can_view_reports", 1)),
        "last_login_at": row.get("last_login_at"),
    }


def refresh_user_session(user_id: int) -> dict[str, Any] | None:
    """Reload current user profile and verify the account is still active."""
    row = fetch_one("SELECT id, role, is_active FROM users WHERE id = %s", (user_id,))
    if not row or not bool(row["is_active"]):
        return None
    role = row["role"]
    if role == "employee":
        detail = fetch_one(
            """
            SELECT u.*, e.id AS employee_id, e.employee_code, e.department,
                   e.designation, e.phone AS role_phone, e.email AS role_email,
                   e.can_manage_inventory, e.can_manage_orders, e.can_view_reports
            FROM users u
            JOIN employees e ON e.user_id = u.id
            WHERE u.id = %s
            """,
            (user_id,),
        )
    elif role == "storekeeper":
        detail = fetch_one(
            """
            SELECT u.*, s.id AS storekeeper_id, s.storekeeper_code, s.assigned_zone,
                   s.shift, s.phone AS role_phone, s.email AS role_email
            FROM users u
            JOIN storekeepers s ON s.user_id = u.id
            WHERE u.id = %s
            """,
            (user_id,),
        )
    else:
        detail = fetch_one("SELECT * FROM users WHERE id = %s", (user_id,))

    if not detail:
        return None

    return {
        "user_id": detail["id"],
        "username": detail["username"],
        "full_name": detail["full_name"],
        "email": detail.get("role_email") or detail.get("email") or "",
        "role": detail["role"],
        "employee_id": detail.get("employee_id"),
        "employee_code": detail.get("employee_code"),
        "storekeeper_id": detail.get("storekeeper_id"),
        "storekeeper_code": detail.get("storekeeper_code"),
        "department": detail.get("department"),
        "designation": detail.get("designation"),
        "assigned_zone": detail.get("assigned_zone"),
        "shift": detail.get("shift"),
        "phone": detail.get("role_phone") or "",
        "can_manage_inventory": bool(detail.get("can_manage_inventory", 1)),
        "can_manage_orders": bool(detail.get("can_manage_orders", 1)),
        "can_view_reports": bool(detail.get("can_view_reports", 1)),
        "last_login_at": detail.get("last_login_at"),
    }


def touch_user_activity(user_id: int) -> None:
    """Update heartbeat timestamp for online user status tracking."""
    execute_write(
        "UPDATE users SET is_online = 1, last_seen_at = NOW() WHERE id = %s",
        (user_id,),
    )


def logout_user(user_id: int | None) -> None:
    """Mark user offline in MySQL on explicit logout."""
    if user_id is None:
        return
    try:
        execute_write(
            "UPDATE users SET is_online = 0, last_seen_at = NOW() WHERE id = %s",
            (user_id,),
        )
    except Exception:
        pass


def has_permission(user: dict[str, Any] | None, permission: str) -> bool:
    """Check whether the authenticated user holds the specified capability."""
    if not user:
        return False
    role = user.get("role")
    if role == "manager":
        return True
    if permission in {"manage_users", "manage_settings"}:
        return False
    if role == "storekeeper":
        return permission in {"manage_inventory", "manage_orders", "view_reports"}
    if role == "employee":
        mapping = {
            "manage_inventory": bool(user.get("can_manage_inventory", False)),
            "manage_orders": bool(user.get("can_manage_orders", False)),
            "view_reports": bool(user.get("can_view_reports", False)),
        }
        return mapping.get(permission, False)
    return False


def require_role(user: dict[str, Any] | None, allowed_roles: set[str]) -> None:
    """Raise AuthorizationError if user is absent or lacks one of allowed_roles."""
    if not user or user.get("role") not in allowed_roles:
        raise AuthorizationError("You do not have permission to access this resource.")


def change_own_password(user_id: int, current_password: str, new_password: str) -> None:
    """Allow an authenticated user to change their own password securely."""
    row = fetch_one("SELECT id, password_hash FROM users WHERE id = %s AND is_active = 1", (user_id,))
    if not row or not verify_password(current_password, row["password_hash"]):
        raise AuthenticationError("Current password is incorrect.")
    ok, msg = validate_password_strength(new_password)
    if not ok:
        raise AuthenticationError(msg)
    if current_password == new_password:
        raise AuthenticationError("New password must be different from your current password.")
    execute_write("UPDATE users SET password_hash = %s WHERE id = %s", (hash_password(new_password), user_id))


def is_using_default_password(user_id: int, default_password: str = "Manager@123") -> bool:
    """Return True if the specified user still has the default initial password."""
    row = fetch_one("SELECT password_hash FROM users WHERE id = %s", (user_id,))
    if not row:
        return False
    return verify_password(default_password, row["password_hash"])
