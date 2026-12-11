"""Weekly, Monthly, and Automatic Archived Reports page with CSV & PDF export."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from services.auth_service import has_permission
from services.report_service import (
    build_monthly_report_payload,
    build_weekly_report_payload,
    ensure_automatic_reports,
    export_report_csv,
    export_report_pdf,
    get_completed_month_range,
    get_completed_week_range,
    get_current_month_range,
    get_current_week_range,
    get_saved_report_detail,
    list_saved_reports,
    save_report_if_missing,
)

user = st.session_state.get("auth_user")
if not user:
    st.warning("Please sign in to continue.")
    st.stop()

if user["role"] not in {"manager", "storekeeper"} and not has_permission(user, "view_reports"):
    st.error("Access denied. You do not have permission to view reports.", icon=":material/lock:")
    st.stop()

role = user["role"]

with st.container(border=True):
    b_left, b_right = st.columns([3, 1], vertical_alignment="center")
    with b_left:
        st.markdown("**Automatic report schedule**")
        st.caption(
            "Weekly reports are generated automatically on the first day of each week (Monday), and "
            "Monthly reports on the first day of each month. Duplicate periods are prevented automatically."
        )
    with b_right:
        if st.button("Check auto-reports now", icon=":material/autorenew:", width="stretch"):
            res = ensure_automatic_reports()
            if res["weekly_created"] or res["monthly_created"]:
                st.toast("New scheduled report(s) saved to MySQL.", icon=":material/check_circle:")
                st.rerun()
            else:
                st.toast("Scheduled reports are already up to date.", icon=":material/check:")

tab_weekly, tab_monthly, tab_archive = st.tabs(
    [
        ":material/calendar_view_week: Weekly reports",
        ":material/calendar_month: Monthly reports",
        ":material/archive: Saved reports archive",
    ]
)

with tab_weekly:
    w_preset = st.segmented_control(
        "Weekly reporting period",
        options=["Current week (to date)", "Last completed week", "Custom 7-day range"],
        default="Current week (to date)",
        key="weekly_preset",
    ) or "Current week (to date)"

    if w_preset == "Current week (to date)":
        w_start, w_end = get_current_week_range()
    elif w_preset == "Last completed week":
        w_start, w_end = get_completed_week_range()
    else:
        wc1, wc2 = st.columns(2)
        w_start = wc1.date_input("Start date", value=date.today() - timedelta(days=6), key="w_custom_start")
        w_end = wc2.date_input("End date", value=date.today(), key="w_custom_end")
        if w_end < w_start:
            w_end = w_start

    weekly_payload = build_weekly_report_payload(w_start, w_end)
    wkpis = weekly_payload["kpis"]

    st.caption(f"Period: **{w_start.isoformat()}** to **{w_end.isoformat()}**")
    k_cols = st.columns(3)
    k_cols[0].metric("Weekly stock IN (units)", f"{wkpis['weekly_stock_in_units']:,}", border=True)
    k_cols[1].metric("Weekly stock OUT (units)", f"{wkpis['weekly_stock_out_units']:,}", border=True)
    k_cols[2].metric("Products added", f"{wkpis['products_added_count']:,}", border=True)

    k_cols2 = st.columns(3)
    k_cols2[0].metric("Low-stock products", f"{wkpis['low_stock_products_count']:,}", border=True)
    k_cols2[1].metric("Customer orders", f"{wkpis['orders_count']:,}", border=True)
    k_cols2[2].metric("Inventory valuation", f"${wkpis['current_inventory_value']:,.2f}", border=True)

    w_csv = export_report_csv(weekly_payload)
    w_pdf = export_report_pdf(weekly_payload, generated_by=user["username"])
    with st.container(horizontal=True):
        st.download_button(
            "Download Weekly CSV",
            data=w_csv,
            file_name=f"weekly_report_{w_start}_{w_end}.csv",
            mime="text/csv",
            icon=":material/download:",
            type="primary",
        )
        st.download_button(
            "Download Weekly PDF",
            data=w_pdf,
            file_name=f"weekly_report_{w_start}_{w_end}.pdf",
            mime="application/pdf",
            icon=":material/picture_as_pdf:",
        )
        if role == "manager":
            if st.button("Save snapshot to MySQL", icon=":material/save:", key="save_weekly_snapshot"):
                created, _ = save_report_if_missing("Weekly", w_start, w_end, generated_by=user["username"])
                if created:
                    st.toast("Weekly report saved to archive.", icon=":material/check_circle:")
                else:
                    st.info("A Weekly report for this exact period already exists in MySQL (duplicate prevented).")

    with st.container(border=True):
        st.subheader("Weekly stock IN")
        if weekly_payload["stock_in"]:
            st.dataframe(pd.DataFrame(weekly_payload["stock_in"]), hide_index=True)
        else:
            st.caption("No Stock IN transactions in this period.")

    with st.container(border=True):
        st.subheader("Weekly stock OUT")
        if weekly_payload["stock_out"]:
            st.dataframe(pd.DataFrame(weekly_payload["stock_out"]), hide_index=True)
        else:
            st.caption("No Stock OUT transactions in this period.")

    w_c1, w_c2 = st.columns(2)
    with w_c1:
        with st.container(border=True):
            st.subheader("Products added")
            if weekly_payload["products_added"]:
                st.dataframe(pd.DataFrame(weekly_payload["products_added"]), hide_index=True)
            else:
                st.caption("No new products added in this period.")
    with w_c2:
        with st.container(border=True):
            st.subheader("Low-stock products")
            if weekly_payload["low_stock_products"]:
                st.dataframe(pd.DataFrame(weekly_payload["low_stock_products"]), hide_index=True)
            else:
                st.caption("No low-stock products.")

    with st.container(border=True):
        st.subheader("Customer orders")
        if weekly_payload["customer_orders"]:
            st.dataframe(pd.DataFrame(weekly_payload["customer_orders"]), hide_index=True)
        else:
            st.caption("No orders placed in this period.")

    with st.container(border=True):
        st.subheader("Current inventory summary")
        if weekly_payload["current_inventory_summary"]:
            st.dataframe(pd.DataFrame(weekly_payload["current_inventory_summary"]), hide_index=True)
        else:
            st.caption("Inventory is empty.")

with tab_monthly:
    m_preset = st.segmented_control(
        "Monthly reporting period",
        options=["Current month (to date)", "Previous completed month", "Custom month range"],
        default="Current month (to date)",
        key="monthly_preset",
    ) or "Current month (to date)"

    if m_preset == "Current month (to date)":
        m_start, m_end = get_current_month_range()
    elif m_preset == "Previous completed month":
        m_start, m_end = get_completed_month_range()
    else:
        mc1, mc2 = st.columns(2)
        m_start = mc1.date_input("Start date", value=date.today().replace(day=1), key="m_custom_start")
        m_end = mc2.date_input("End date", value=date.today(), key="m_custom_end")
        if m_end < m_start:
            m_end = m_start

    monthly_payload = build_monthly_report_payload(m_start, m_end)
    mkpis = monthly_payload["kpis"]

    st.caption(f"Period: **{m_start.isoformat()}** to **{m_end.isoformat()}**")
    mk1 = st.columns(4)
    mk1[0].metric("Monthly stock IN", f"{mkpis['monthly_stock_in_units']:,}", border=True)
    mk1[1].metric("Monthly stock OUT", f"{mkpis['monthly_stock_out_units']:,}", border=True)
    mk1[2].metric("Total transactions", f"{mkpis['total_transactions']:,}", border=True)
    mk1[3].metric("Inventory value", f"${mkpis['current_inventory_value']:,.2f}", border=True)

    m_csv = export_report_csv(monthly_payload)
    m_pdf = export_report_pdf(monthly_payload, generated_by=user["username"])
    with st.container(horizontal=True):
        st.download_button(
            "Download Monthly CSV",
            data=m_csv,
            file_name=f"monthly_report_{m_start}_{m_end}.csv",
            mime="text/csv",
            icon=":material/download:",
            type="primary",
        )
        st.download_button(
            "Download Monthly PDF",
            data=m_pdf,
            file_name=f"monthly_report_{m_start}_{m_end}.pdf",
            mime="application/pdf",
            icon=":material/picture_as_pdf:",
        )
        if role == "manager":
            if st.button("Save snapshot to MySQL", icon=":material/save:", key="save_monthly_snapshot"):
                created, _ = save_report_if_missing("Monthly", m_start, m_end, generated_by=user["username"])
                if created:
                    st.toast("Monthly report saved to archive.", icon=":material/check_circle:")
                else:
                    st.info("A Monthly report for this exact period already exists in MySQL (duplicate prevented).")

    with st.container(border=True):
        st.subheader("Product-wise stock movement")
        st.dataframe(pd.DataFrame(monthly_payload["product_wise_movement"]), hide_index=True)

    m_c1, m_c2 = st.columns(2)
    with m_c1:
        with st.container(border=True):
            st.subheader("Category-wise inventory")
            st.dataframe(pd.DataFrame(monthly_payload["category_wise_inventory"]), hide_index=True)
    with m_c2:
        with st.container(border=True):
            st.subheader("Customer order summary")
            if monthly_payload["customer_order_summary"]:
                st.dataframe(pd.DataFrame(monthly_payload["customer_order_summary"]), hide_index=True)
            else:
                st.caption("No orders recorded in this period.")

    with st.container(border=True):
        st.subheader("Monthly stock IN and OUT transactions")
        if monthly_payload["monthly_stock_movements"]:
            st.dataframe(pd.DataFrame(monthly_payload["monthly_stock_movements"]), hide_index=True)
        else:
            st.caption("No stock transactions recorded in this period.")

    m_b1, m_b2 = st.columns(2)
    with m_b1:
        with st.container(border=True):
            st.subheader("Low-stock product summary")
            if monthly_payload["low_stock_products"]:
                st.dataframe(pd.DataFrame(monthly_payload["low_stock_products"]), hide_index=True)
            else:
                st.caption("No low-stock products.")
    with m_b2:
        with st.container(border=True):
            st.subheader("Monthly inventory summary")
            if monthly_payload["monthly_inventory_summary"]:
                st.dataframe(pd.DataFrame(monthly_payload["monthly_inventory_summary"]), hide_index=True)
            else:
                st.caption("No products in inventory.")

with tab_archive:
    st.subheader("Stored reports in MySQL")
    arch_type = st.segmented_control(
        "Filter archive",
        options=["ALL", "Weekly", "Monthly"],
        default="ALL",
        key="archive_type_filter",
    ) or "ALL"

    saved_reports = list_saved_reports(arch_type)
    if saved_reports:
        rdf = pd.DataFrame(saved_reports)
        st.dataframe(
            rdf[["report_code", "report_type", "period_start", "period_end", "generated_by", "created_at"]],
            column_config={
                "report_code": "Report Code",
                "report_type": "Type",
                "period_start": "Period Start",
                "period_end": "Period End",
                "generated_by": "Generated By",
                "created_at": st.column_config.DatetimeColumn("Created At", format="YYYY-MM-DD HH:mm:ss"),
            },
            hide_index=True,
        )

        rep_map = {r["id"]: r for r in saved_reports}
        sel_rep_id = st.selectbox(
            "Select a stored report to view or download",
            options=list(rep_map.keys()),
            format_func=lambda rid: (
                f"{rep_map[rid]['report_code']} ({rep_map[rid]['report_type']}: "
                f"{rep_map[rid]['period_start']} to {rep_map[rid]['period_end']})"
            ),
            key="archive_selected_id",
        )
        detail = get_saved_report_detail(sel_rep_id) if sel_rep_id else None
        if detail:
            payload = detail["payload"]
            arch_pdf = export_report_pdf(
                payload,
                generated_by=detail["generated_by"],
                created_at=str(detail["created_at"])[:19],
            )
            with st.container(border=True):
                st.markdown(f"**{detail['report_code']}** — {detail['report_type']} Report")
                st.caption(
                    f"Period: {detail['period_start']} to {detail['period_end']}  |  "
                    f"Generated by: {detail['generated_by']}  |  Created: {str(detail['created_at'])[:19]}"
                )
                with st.container(horizontal=True):
                    st.download_button(
                        "Download stored CSV",
                        data=detail["report_csv"],
                        file_name=f"{detail['report_code']}.csv",
                        mime="text/csv",
                        icon=":material/download:",
                        type="primary",
                    )
                    st.download_button(
                        "Download stored PDF",
                        data=arch_pdf,
                        file_name=f"{detail['report_code']}.pdf",
                        mime="application/pdf",
                        icon=":material/picture_as_pdf:",
                    )
                st.json(payload.get("kpis", {}))
    else:
        st.info("No stored reports found yet. Use 'Check auto-reports now' or save a snapshot.", icon=":material/archive:")
