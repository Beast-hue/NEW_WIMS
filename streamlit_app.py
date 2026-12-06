"""Main entry point for the Warehouse Inventory Management System."""

from __future__ import annotations

import time

import streamlit as st

from config import get_app_config, get_mysql_config
from database.db import DatabaseError, check_connection, reset_pool
from database.seed import is_database_seeded, seed_database
from services.auth_service import (
    AuthenticationError,
    authenticate_user,
    change_own_password,
    has_permission,
    is_using_default_password,
    logout_user,
    refresh_user_session,
    touch_user_activity,
)
from services.report_service import ensure_automatic_reports
from utils.ui_helpers import ROLE_DISPLAY, render_role_badge

st.set_page_config(
    page_title="Warehouse Inventory Management System",
    page_icon=":material/warehouse:",
    layout="wide",
)

# Initialize session state cleanly in one place
st.session_state.setdefault("auth_user", None)
st.session_state.setdefault("db_bootstrapped", False)
st.session_state.setdefault("auto_reports_checked", False)
st.session_state.setdefault("last_heartbeat_mono", 0.0)


def _bootstrap_database_once() -> tuple[bool, str]:
    """Ensure MySQL schema and initial manager account exist on first run."""
    if st.session_state.db_bootstrapped:
        return True, ""
    try:
        app_cfg = get_app_config()
        ok, msg = check_connection()
        if not ok:
            seed_database(force_demo_data=app_cfg.seed_demo_data)
            ok, msg = check_connection()
            if not ok:
                return False, msg
        elif not is_database_seeded():
            seed_database(force_demo_data=app_cfg.seed_demo_data)
        st.session_state.db_bootstrapped = True
        return True, msg
    except DatabaseError as exc:
        return False, str(exc)
    except Exception as exc:
        return False, f"Database initialization error: {exc}"


@st.dialog("Change your password")
def _change_password_dialog(user_id: int) -> None:
    """Modal dialog allowing any signed-in user to update their password."""
    with st.form("change_own_password_form", border=False):
        cur_pw = st.text_input("Current password", type="password")
        new_pw = st.text_input("New password (min. 6 characters)", type="password")
        confirm_pw = st.text_input("Confirm new password", type="password")
        submitted = st.form_submit_button("Update password", type="primary", width="stretch")

    if submitted:
        if new_pw != confirm_pw:
            st.error("New password and confirmation do not match.", icon=":material/error:")
            return
        try:
            change_own_password(user_id, cur_pw, new_pw)
            st.toast("Your password has been updated.", icon=":material/check_circle:")
            st.rerun()
        except AuthenticationError as exc:
            st.error(str(exc), icon=":material/lock:")


def _render_login_view() -> None:
    """Render the professional 3-role authentication screen."""
    app_cfg = get_app_config()
    st.space("medium")
    _, center_col, _ = st.columns([1.2, 2.2, 1.2])
    with center_col:
        with st.container(border=True):
            st.markdown("### :material/warehouse: Warehouse Inventory Management System")
            st.caption(
                "Design and Development of a Web Based Warehouse Inventory Management System "
                "— Python, Streamlit & MySQL"
            )

            role_choice = st.segmented_control(
                "Select your role",
                options=["manager", "employee", "storekeeper"],
                format_func=lambda r: ROLE_DISPLAY[r][0],
                default="manager",
                key="login_role_selector",
                width="stretch",
            )
            selected_role = role_choice or "manager"

            id_label = "Employee ID" if selected_role == "employee" else "Username"
            id_placeholder = (
                "e.g. EMP-1001"
                if selected_role == "employee"
                else ("e.g. manager" if selected_role == "manager" else "e.g. storekeeper1")
            )

            with st.form("login_form", border=False):
                identifier = st.text_input(
                    id_label,
                    placeholder=id_placeholder,
                    key="login_identifier_input",
                )
                password = st.text_input(
                    "Password",
                    type="password",
                    placeholder="Enter your password",
                    key="login_password_input",
                )
                submitted = st.form_submit_button(
                    f"Sign in as {ROLE_DISPLAY[selected_role][0]}",
                    type="primary",
                    icon=":material/login:",
                    width="stretch",
                )

            if submitted:
                try:
                    user = authenticate_user(selected_role, identifier, password)
                    st.session_state.auth_user = user
                    st.session_state.auto_reports_checked = False
                    st.session_state.last_heartbeat_mono = time.monotonic()
                    st.rerun()
                except AuthenticationError as exc:
                    st.error(str(exc), icon=":material/lock:")
                except DatabaseError as exc:
                    st.error(f"Database connection failed: {exc}", icon=":material/database:")

        if app_cfg.show_demo_credentials:
            with st.expander("Default seeded accounts for evaluation", icon=":material/info:"):
                st.markdown(
                    """
                    - **Manager**: username `manager` / password `Manager@123`
                    - **Employee**: Employee ID `EMP-1001` (or `EMP-1002`) / password `Employee@123`
                    - **Storekeeper**: username `storekeeper1` (or `storekeeper2`) / password `Storekeeper@123`
                    """
                )
                st.caption(
                    "Managers can create new Employee/Storekeeper accounts and reset passwords in User Management."
                )


def _render_top_left_profile_bar(user: dict, page_title: str, page_icon: str) -> None:
    """Render the top-left profile icon menu alongside the active page header."""
    with st.container(horizontal=True, vertical_alignment="center"):
        pop_label = f"{user['username']}"
        with st.popover(pop_label, icon=":material/account_circle:"):
            st.markdown(f"**{user['full_name']}**")
            render_role_badge(user["role"])
            st.caption(f"Username: `{user['username']}`")
            if user.get("employee_code"):
                st.caption(f"Employee ID: `{user['employee_code']}`")
            if user.get("storekeeper_code"):
                st.caption(f"Storekeeper ID: `{user['storekeeper_code']}`")

            with st.container(border=True):
                st.markdown("**Profile information**")
                if user.get("email"):
                    st.caption(f"Email: {user['email']}")
                if user.get("phone"):
                    st.caption(f"Phone: {user['phone']}")
                if user.get("department"):
                    st.caption(f"Department: {user['department']}")
                if user.get("designation"):
                    st.caption(f"Designation: {user['designation']}")
                if user.get("assigned_zone"):
                    st.caption(f"Assigned zone: {user['assigned_zone']}")
                if user.get("shift"):
                    st.caption(f"Shift: {user['shift']}")
                if user.get("last_login_at"):
                    st.caption(f"Last login: {str(user['last_login_at'])[:19]}")

            if st.button(
                "Change password",
                icon=":material/key:",
                key="top_left_change_pw_btn",
                width="stretch",
            ):
                _change_password_dialog(user["user_id"])

            if st.button(
                "Logout",
                type="primary",
                icon=":material/logout:",
                key="top_left_logout_btn",
                width="stretch",
            ):
                logout_user(user.get("user_id"))
                st.session_state.auth_user = None
                st.session_state.auto_reports_checked = False
                st.session_state.last_heartbeat_mono = 0.0
                st.rerun()

        st.markdown(f"## {page_icon} {page_title}")


# 1. Verify MySQL readiness
db_ok, db_message = _bootstrap_database_once()
if not db_ok:
    st.error("Unable to connect to MySQL database.", icon=":material/database:")
    app_cfg = get_app_config()
    mysql_cfg = get_mysql_config()
    safe_msg = db_message
    if mysql_cfg.password:
        safe_msg = safe_msg.replace(mysql_cfg.password, "***")
    try:
        has_mysql_secret = "mysql" in st.secrets
    except Exception:
        has_mysql_secret = False

    if app_cfg.is_production:
        st.markdown(
            "Please verify your MySQL connection settings in Streamlit Secrets (`[mysql]`) "
            "or container environment variables (`MYSQL_HOST` / `MYSQL_URL`)."
        )
    else:
        st.markdown(
            f"""
            **Error details:** `{safe_msg}`

            Please ensure MySQL Server 8.0 is running and configure your credentials in `.env`
            (see `.env.example`) or `.streamlit/secrets.toml` (see `.streamlit/secrets.toml.example`).
            """
        )

    with st.expander("Connection diagnostics (passwords hidden)", icon=":material/troubleshoot:"):
        st.code(
            f"Target host: {mysql_cfg.host}:{mysql_cfg.port}\n"
            f"Database:    {mysql_cfg.database}\n"
            f"User:        {mysql_cfg.user}\n"
            f"SSL mode:    {mysql_cfg.ssl_mode or 'default'}\n"
            f"SSL CA:      {'configured' if mysql_cfg.ssl_ca_path else 'none'}\n"
            f"Secrets [mysql] detected: {has_mysql_secret}\n"
            f"Error:       {safe_msg}",
            language="text",
        )
        if mysql_cfg.host in {"127.0.0.1", "localhost"} and app_cfg.is_production:
            st.warning(
                "Host is still `127.0.0.1` — Streamlit Cloud did not find `[mysql]` secrets. "
                "Open **Manage app → Settings → Secrets** in Streamlit Cloud and paste your cloud MySQL `[mysql]` settings.",
                icon=":material/info:",
            )

    if st.button("Retry database connection", type="primary", icon=":material/refresh:"):
        reset_pool()
        st.rerun()
    st.stop()

# 2. Enforce authentication gate
current_user = st.session_state.get("auth_user")
if not current_user:
    _render_login_view()
    st.stop()

# 3. Validate account is still active in MySQL and throttle online heartbeat writes
refreshed = refresh_user_session(current_user["user_id"])
if not refreshed:
    st.session_state.auth_user = None
    st.warning("Your session has ended or your account was deactivated.", icon=":material/lock:")
    _render_login_view()
    st.stop()

st.session_state.auth_user = refreshed
now_mono = time.monotonic()
if now_mono - float(st.session_state.get("last_heartbeat_mono", 0.0)) >= 60.0:
    touch_user_activity(refreshed["user_id"])
    st.session_state.last_heartbeat_mono = now_mono

# 4. Run automatic weekly/monthly report check once per session
if not st.session_state.auto_reports_checked:
    try:
        ensure_automatic_reports()
    except Exception:
        pass
    st.session_state.auto_reports_checked = True

# 5. Build role-based navigation
role = refreshed["role"]
pages: list[st.Page] = [
    st.Page("app_pages/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
]

if role in {"manager", "storekeeper"} or has_permission(refreshed, "manage_inventory"):
    pages.append(
        st.Page("app_pages/inventory.py", title="Inventory management", icon=":material/inventory_2:")
    )

if role in {"manager", "storekeeper"} or has_permission(refreshed, "manage_orders"):
    pages.append(
        st.Page("app_pages/transactions_orders.py", title="Stock transactions & orders", icon=":material/swap_horiz:")
    )

if role in {"manager", "storekeeper"} or has_permission(refreshed, "view_reports"):
    pages.append(
        st.Page("app_pages/reports.py", title="Reports", icon=":material/assessment:")
    )

if role == "manager":
    pages.append(
        st.Page("app_pages/user_management.py", title="User management", icon=":material/manage_accounts:")
    )

nav = st.navigation(pages, position="sidebar")

with st.sidebar:
    st.caption(f"Signed in as **{refreshed['full_name']}**")
    render_role_badge(role)
    if refreshed.get("employee_code"):
        st.caption(f"Employee ID: `{refreshed['employee_code']}`")
    elif refreshed.get("assigned_zone"):
        st.caption(f"Zone: {refreshed['assigned_zone']}")
    st.caption("MySQL live connection active")

_render_top_left_profile_bar(refreshed, nav.title, nav.icon)

app_cfg = get_app_config()
if app_cfg.is_production and role == "manager" and is_using_default_password(refreshed["user_id"]):
    st.warning(
        "Security notice: You are using the default initial Manager password. "
        "Open your profile menu in the top-left corner and click **Change password**.",
        icon=":material/security:",
    )

nav.run()
