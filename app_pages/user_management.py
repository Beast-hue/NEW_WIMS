"""Manager-only User Management page for employees, storekeepers, passwords, and online status."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.auth_service import AuthorizationError
from services.inventory_service import ValidationError
from services.user_service import (
    create_employee_account,
    create_storekeeper_account,
    generate_next_employee_code,
    generate_next_storekeeper_credentials,
    list_employees,
    list_online_users,
    list_storekeepers,
    reset_user_password,
    set_user_active_status,
    update_employee_details,
    update_storekeeper_details,
)
from utils.security import generate_secure_password

user = st.session_state.get("auth_user")
if not user or user.get("role") != "manager":
    st.error("Access denied. User Management is restricted exclusively to the Warehouse Manager.", icon=":material/lock:")
    st.stop()

st.session_state.setdefault("generated_emp_code", generate_next_employee_code())
st.session_state.setdefault("generated_emp_pw", generate_secure_password())
default_stk_uname, default_stk_code = generate_next_storekeeper_credentials()
st.session_state.setdefault("generated_stk_uname", default_stk_uname)
st.session_state.setdefault("generated_stk_code", default_stk_code)
st.session_state.setdefault("generated_stk_pw", generate_secure_password())

tab_online, tab_emp, tab_stk = st.tabs(
    [
        ":material/sensors: Live online status",
        ":material/badge: Employee accounts",
        ":material/warehouse: Storekeeper accounts",
    ]
)

with tab_online:
    online_rows = list_online_users()
    online_count = sum(1 for r in online_rows if r["effective_online"])
    active_count = sum(1 for r in online_rows if r["is_active"])

    oc = st.columns(3)
    oc[0].metric("Total accounts", f"{len(online_rows)}", border=True)
    oc[1].metric("Active accounts", f"{active_count}", border=True)
    oc[2].metric("Currently online", f"{online_count}", border=True)

    if online_rows:
        odf = pd.DataFrame(online_rows)
        odf["online_status"] = odf["effective_online"].map(lambda v: "🟢 Online" if v else "⚪ Offline")
        odf["account_status"] = odf["is_active"].map(lambda v: "Active" if v else "Deactivated")
        st.dataframe(
            odf[
                [
                    "staff_code",
                    "username",
                    "full_name",
                    "role",
                    "online_status",
                    "account_status",
                    "last_login_at",
                    "last_seen_at",
                ]
            ],
            column_config={
                "staff_code": "ID / Code",
                "username": "Username",
                "full_name": "Full Name",
                "role": "Role",
                "online_status": "Live Status",
                "account_status": "Account",
                "last_login_at": st.column_config.DatetimeColumn("Last Login", format="YYYY-MM-DD HH:mm:ss"),
                "last_seen_at": st.column_config.DatetimeColumn("Last Activity", format="YYYY-MM-DD HH:mm:ss"),
            },
            hide_index=True,
        )

with tab_emp:
    e_left, e_right = st.columns([1.15, 1.35])
    with e_left:
        with st.container(border=True):
            st.subheader("Create employee account")
            g1, g2 = st.columns(2)
            if g1.button("Generate Employee ID", icon=":material/autorenew:", width="stretch"):
                st.session_state.generated_emp_code = generate_next_employee_code()
            if g2.button("Generate password", icon=":material/key:", width="stretch"):
                st.session_state.generated_emp_pw = generate_secure_password()

            with st.form("create_employee_form", border=False):
                emp_code = st.text_input("Employee ID *", value=st.session_state.generated_emp_code)
                emp_name = st.text_input("Full name *", placeholder="e.g. Aarav Deshmukh")
                emp_pw = st.text_input("Password *", value=st.session_state.generated_emp_pw)
                c1, c2 = st.columns(2)
                emp_dept = c1.text_input("Department", value="Operations")
                emp_desig = c2.text_input("Designation", value="Inventory Associate")
                c3, c4 = st.columns(2)
                emp_email = c3.text_input("Email", placeholder="employee@warehouse.local")
                emp_phone = c4.text_input("Phone", placeholder="+91-...")
                st.markdown("**Role permissions**")
                p1, p2, p3 = st.columns(3)
                can_inv = p1.checkbox("Inventory", value=True)
                can_ord = p2.checkbox("Orders", value=True)
                can_rep = p3.checkbox("Reports", value=True)

                if st.form_submit_button("Create employee", type="primary", icon=":material/person_add:", width="stretch"):
                    try:
                        create_employee_account(
                            caller=user,
                            employee_code=emp_code,
                            full_name=emp_name,
                            password=emp_pw,
                            department=emp_dept,
                            designation=emp_desig,
                            email=emp_email,
                            phone=emp_phone,
                            can_manage_inventory=can_inv,
                            can_manage_orders=can_ord,
                            can_view_reports=can_rep,
                        )
                        st.toast(f"Created employee {emp_code} ({emp_name}).", icon=":material/check_circle:")
                        st.session_state.generated_emp_code = generate_next_employee_code()
                        st.session_state.generated_emp_pw = generate_secure_password()
                        st.rerun()
                    except (ValidationError, AuthorizationError) as exc:
                        st.error(str(exc), icon=":material/error:")

    with e_right:
        with st.container(border=True):
            st.subheader("Manage employees")
            employees = list_employees()
            if employees:
                edf = pd.DataFrame(employees)
                edf["online"] = edf["effective_online"].map(lambda v: "🟢 Online" if v else "⚪ Offline")
                edf["active"] = edf["is_active"].map(lambda v: "Active" if v else "Inactive")
                st.dataframe(
                    edf[
                        [
                            "employee_code",
                            "full_name",
                            "department",
                            "designation",
                            "online",
                            "active",
                        ]
                    ],
                    column_config={
                        "employee_code": "Employee ID",
                        "full_name": "Name",
                        "department": "Department",
                        "designation": "Designation",
                        "online": "Online",
                        "active": "Status",
                    },
                    hide_index=True,
                )

                emp_lookup = {e["user_id"]: e for e in employees}
                sel_e_uid = st.selectbox(
                    "Select employee to edit / manage",
                    options=list(emp_lookup.keys()),
                    format_func=lambda uid: f"{emp_lookup[uid]['employee_code']} — {emp_lookup[uid]['full_name']}",
                    key="manage_emp_uid",
                )
                cur_e = emp_lookup[sel_e_uid]

                with st.form("edit_employee_form", border=False):
                    u_name = st.text_input("Full name", value=cur_e["full_name"])
                    ec1, ec2 = st.columns(2)
                    u_dept = ec1.text_input("Department", value=cur_e["department"])
                    u_desig = ec2.text_input("Designation", value=cur_e["designation"])
                    ec3, ec4 = st.columns(2)
                    u_email = ec3.text_input("Email", value=cur_e.get("email") or "")
                    u_phone = ec4.text_input("Phone", value=cur_e.get("phone") or "")
                    ep1, ep2, ep3 = st.columns(3)
                    u_inv = ep1.checkbox("Inventory access", value=bool(cur_e["can_manage_inventory"]))
                    u_ord = ep2.checkbox("Orders access", value=bool(cur_e["can_manage_orders"]))
                    u_rep = ep3.checkbox("Reports access", value=bool(cur_e["can_view_reports"]))
                    if st.form_submit_button("Update employee details", type="primary", width="stretch"):
                        try:
                            update_employee_details(
                                caller=user,
                                user_id=sel_e_uid,
                                full_name=u_name,
                                department=u_dept,
                                designation=u_desig,
                                email=u_email,
                                phone=u_phone,
                                can_manage_inventory=u_inv,
                                can_manage_orders=u_ord,
                                can_view_reports=u_rep,
                            )
                            st.toast("Employee details updated.", icon=":material/check_circle:")
                            st.rerun()
                        except (ValidationError, AuthorizationError) as exc:
                            st.error(str(exc))

                a_col, r_col = st.columns(2)
                with a_col:
                    is_active_now = bool(cur_e["is_active"])
                    btn_label = "Deactivate account" if is_active_now else "Activate account"
                    if st.button(btn_label, icon=":material/toggle_on:", key="toggle_emp_active", width="stretch"):
                        try:
                            set_user_active_status(user, sel_e_uid, not is_active_now)
                            st.toast(
                                f"Account {'deactivated' if is_active_now else 'activated'}.",
                                icon=":material/check_circle:",
                            )
                            st.rerun()
                        except (ValidationError, AuthorizationError) as exc:
                            st.error(str(exc))
                with r_col:
                    with st.popover("Reset password", icon=":material/lock_reset:", width="stretch"):
                        with st.form("reset_emp_pw_form", border=False):
                            new_emp_pw = st.text_input("New password", type="password", key="reset_emp_pw_in")
                            if st.form_submit_button("Save new password", type="primary", width="stretch"):
                                try:
                                    reset_user_password(user, sel_e_uid, new_emp_pw)
                                    st.toast("Password reset successfully.", icon=":material/check_circle:")
                                except (ValidationError, AuthorizationError) as exc:
                                    st.error(str(exc))
            else:
                st.info("No employee accounts created yet.")

with tab_stk:
    s_left, s_right = st.columns([1.15, 1.35])
    with s_left:
        with st.container(border=True):
            st.subheader("Create storekeeper account")
            sg1, sg2 = st.columns(2)
            if sg1.button("Generate username & ID", icon=":material/autorenew:", width="stretch"):
                uname, scode = generate_next_storekeeper_credentials()
                st.session_state.generated_stk_uname = uname
                st.session_state.generated_stk_code = scode
            if sg2.button("Generate password", icon=":material/key:", key="gen_stk_pw_btn", width="stretch"):
                st.session_state.generated_stk_pw = generate_secure_password()

            with st.form("create_storekeeper_form", border=False):
                stk_uname = st.text_input("Storekeeper username *", value=st.session_state.generated_stk_uname)
                stk_code = st.text_input("Storekeeper code *", value=st.session_state.generated_stk_code)
                stk_name = st.text_input("Full name *", placeholder="e.g. Sneha Joshi")
                stk_pw = st.text_input("Password *", value=st.session_state.generated_stk_pw)
                sc1, sc2 = st.columns(2)
                stk_zone = sc1.text_input("Assigned zone", value="Zone A")
                stk_shift = sc2.selectbox("Shift", options=["Morning Shift", "Evening Shift", "Night Shift"])
                sc3, sc4 = st.columns(2)
                stk_email = sc3.text_input("Email", placeholder="storekeeper@warehouse.local")
                stk_phone = sc4.text_input("Phone", placeholder="+91-...")

                if st.form_submit_button("Create storekeeper", type="primary", icon=":material/person_add:", width="stretch"):
                    try:
                        create_storekeeper_account(
                            caller=user,
                            username=stk_uname,
                            storekeeper_code=stk_code,
                            full_name=stk_name,
                            password=stk_pw,
                            assigned_zone=stk_zone,
                            shift=stk_shift,
                            email=stk_email,
                            phone=stk_phone,
                        )
                        st.toast(f"Created storekeeper '{stk_uname}'.", icon=":material/check_circle:")
                        uname, scode = generate_next_storekeeper_credentials()
                        st.session_state.generated_stk_uname = uname
                        st.session_state.generated_stk_code = scode
                        st.session_state.generated_stk_pw = generate_secure_password()
                        st.rerun()
                    except (ValidationError, AuthorizationError) as exc:
                        st.error(str(exc), icon=":material/error:")

    with s_right:
        with st.container(border=True):
            st.subheader("Manage storekeepers")
            storekeepers = list_storekeepers()
            if storekeepers:
                sdf = pd.DataFrame(storekeepers)
                sdf["online"] = sdf["effective_online"].map(lambda v: "🟢 Online" if v else "⚪ Offline")
                sdf["active"] = sdf["is_active"].map(lambda v: "Active" if v else "Inactive")
                st.dataframe(
                    sdf[
                        [
                            "storekeeper_code",
                            "username",
                            "full_name",
                            "assigned_zone",
                            "shift",
                            "online",
                            "active",
                        ]
                    ],
                    column_config={
                        "storekeeper_code": "Code",
                        "username": "Username",
                        "full_name": "Name",
                        "assigned_zone": "Zone",
                        "shift": "Shift",
                        "online": "Online",
                        "active": "Status",
                    },
                    hide_index=True,
                )

                stk_lookup = {s["user_id"]: s for s in storekeepers}
                sel_s_uid = st.selectbox(
                    "Select storekeeper to edit / manage",
                    options=list(stk_lookup.keys()),
                    format_func=lambda uid: f"{stk_lookup[uid]['username']} — {stk_lookup[uid]['full_name']}",
                    key="manage_stk_uid",
                )
                cur_s = stk_lookup[sel_s_uid]

                with st.form("edit_storekeeper_form", border=False):
                    us_name = st.text_input("Full name", value=cur_s["full_name"])
                    ss1, ss2 = st.columns(2)
                    us_zone = ss1.text_input("Assigned zone", value=cur_s["assigned_zone"])
                    shift_opts = ["Morning Shift", "Evening Shift", "Night Shift"]
                    shift_idx = shift_opts.index(cur_s["shift"]) if cur_s["shift"] in shift_opts else 0
                    us_shift = ss2.selectbox("Shift", options=shift_opts, index=shift_idx)
                    ss3, ss4 = st.columns(2)
                    us_email = ss3.text_input("Email", value=cur_s.get("email") or "")
                    us_phone = ss4.text_input("Phone", value=cur_s.get("phone") or "")
                    if st.form_submit_button("Update storekeeper details", type="primary", width="stretch"):
                        try:
                            update_storekeeper_details(
                                caller=user,
                                user_id=sel_s_uid,
                                full_name=us_name,
                                assigned_zone=us_zone,
                                shift=us_shift,
                                email=us_email,
                                phone=us_phone,
                            )
                            st.toast("Storekeeper details updated.", icon=":material/check_circle:")
                            st.rerun()
                        except (ValidationError, AuthorizationError) as exc:
                            st.error(str(exc))

                sa_col, sr_col = st.columns(2)
                with sa_col:
                    s_active_now = bool(cur_s["is_active"])
                    s_btn_label = "Deactivate account" if s_active_now else "Activate account"
                    if st.button(s_btn_label, icon=":material/toggle_on:", key="toggle_stk_active", width="stretch"):
                        try:
                            set_user_active_status(user, sel_s_uid, not s_active_now)
                            st.toast(
                                f"Storekeeper account {'deactivated' if s_active_now else 'activated'}.",
                                icon=":material/check_circle:",
                            )
                            st.rerun()
                        except (ValidationError, AuthorizationError) as exc:
                            st.error(str(exc))
                with sr_col:
                    with st.popover("Reset password", icon=":material/lock_reset:", key="stk_reset_pop", width="stretch"):
                        with st.form("reset_stk_pw_form", border=False):
                            new_stk_pw = st.text_input("New password", type="password", key="reset_stk_pw_in")
                            if st.form_submit_button("Save new password", type="primary", width="stretch"):
                                try:
                                    reset_user_password(user, sel_s_uid, new_stk_pw)
                                    st.toast("Storekeeper password reset.", icon=":material/check_circle:")
                                except (ValidationError, AuthorizationError) as exc:
                                    st.error(str(exc))
            else:
                st.info("No storekeeper accounts created yet.")
