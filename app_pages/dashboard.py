"""Role-aware Dashboard page powered by live MySQL queries and Altair charts."""

from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from services.dashboard_service import (
    get_category_chart_data,
    get_manager_kpis,
    get_monthly_transaction_analysis,
    get_order_status_analysis,
    get_staff_kpis,
    get_stock_alerts_and_distribution,
    get_weekly_stock_flow,
)
from services.inventory_service import ValidationError, update_stock_threshold_settings
from services.transaction_service import list_orders, list_stock_transactions
from utils.ui_helpers import format_order_indicator, format_stock_indicator

user = st.session_state.get("auth_user")
if not user:
    st.warning("Please sign in to continue.")
    st.stop()

role = user["role"]
alerts_data = get_stock_alerts_and_distribution()
counts = alerts_data["counts"]
stock_items = alerts_data["items"]
threshold_cfg = alerts_data["settings"]

if role == "manager":
    kpis = get_manager_kpis()

    # Row 1 & Row 2: 6 Summary Cards
    r1 = st.columns(3)
    with r1[0]:
        st.metric("Total products", f"{kpis['total_products']:,}", border=True)
    with r1[1]:
        st.metric("Total units in stock", f"{kpis['total_units']:,}", border=True)
    with r1[2]:
        st.metric("Total product categories", f"{kpis['total_categories']:,}", border=True)

    r2 = st.columns(3)
    with r2[0]:
        st.metric("Total employees", f"{kpis['total_employees']:,}", border=True)
    with r2[1]:
        st.metric("Online employees", f"{kpis['online_employees']:,}", border=True)
    with r2[2]:
        st.metric("Total orders", f"{kpis['total_orders']:,}", border=True)

    # Stock Level Alerts & Configurable Thresholds
    with st.container(border=True):
        hdr_col, cfg_col = st.columns([3, 1], vertical_alignment="center")
        with hdr_col:
            st.subheader("Stock level alerts")
            st.caption(
                f"LOW: qty <= reorder level  |  MEDIUM: up to max(reorder × {threshold_cfg['medium_multiplier']:.1f}, "
                f"reorder + {threshold_cfg['medium_min_buffer']})  |  HIGH: above medium threshold"
            )
        with cfg_col:
            with st.popover("Configure thresholds", icon=":material/tune:", width="stretch"):
                with st.form("threshold_form", border=False):
                    mult_val = st.number_input(
                        "Medium threshold multiplier",
                        min_value=1.1,
                        max_value=10.0,
                        value=float(threshold_cfg["medium_multiplier"]),
                        step=0.1,
                    )
                    buf_val = st.number_input(
                        "Minimum medium buffer (units)",
                        min_value=1,
                        max_value=1000,
                        value=int(threshold_cfg["medium_min_buffer"]),
                        step=1,
                    )
                    if st.form_submit_button("Save thresholds", type="primary", width="stretch"):
                        try:
                            update_stock_threshold_settings(float(mult_val), int(buf_val))
                            st.toast("Stock thresholds updated.", icon=":material/check_circle:")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(str(exc))

        with st.container(horizontal=True):
            st.badge(f"LOW stock: {counts['LOW']}", icon=":material/error:", color="red")
            st.badge(f"MEDIUM stock: {counts['MEDIUM']}", icon=":material/warning:", color="orange")
            st.badge(f"HIGH stock: {counts['HIGH']}", icon=":material/check_circle:", color="green")

        alert_filter = st.segmented_control(
            "Filter stock alert level",
            options=["LOW", "MEDIUM", "HIGH", "ALL"],
            default="LOW",
            key="mgr_alert_filter",
        ) or "LOW"

        filtered_alerts = [
            item for item in stock_items
            if alert_filter == "ALL" or item["stock_status"] == alert_filter
        ]
        if filtered_alerts:
            alert_df = pd.DataFrame(filtered_alerts)
            alert_df["status_indicator"] = alert_df["stock_status"].map(format_stock_indicator)
            display_cols = [
                "sku",
                "name",
                "category_name",
                "quantity",
                "reorder_level",
                "unit_of_measurement",
                "status_indicator",
                "warehouse_location",
            ]
            st.dataframe(
                alert_df[display_cols],
                column_config={
                    "sku": "SKU",
                    "name": "Product name",
                    "category_name": "Category",
                    "quantity": st.column_config.NumberColumn("Available qty", format="%d"),
                    "reorder_level": st.column_config.NumberColumn("Reorder level", format="%d"),
                    "unit_of_measurement": "Unit",
                    "status_indicator": "Stock status",
                    "warehouse_location": "Location",
                },
                hide_index=True,
                key="mgr_stock_alerts_table",
            )
        else:
            st.caption(f"No products currently in {alert_filter} stock status.")

    # Interactive Charts Section (6 required charts)
    cat_rows = get_category_chart_data()
    weekly_rows = get_weekly_stock_flow(days=7)
    monthly_rows = get_monthly_transaction_analysis(months=6)
    order_rows = get_order_status_analysis()

    c_row1_left, c_row1_right = st.columns(2)
    with c_row1_left:
        with st.container(border=True):
            st.subheader("Product category distribution")
            if cat_rows:
                cat_df = pd.DataFrame(cat_rows)
                chart1 = (
                    alt.Chart(cat_df)
                    .mark_arc(innerRadius=48)
                    .encode(
                        theta=alt.Theta("product_count:Q", title="Products"),
                        color=alt.Color("category:N", title="Category"),
                        tooltip=[
                            alt.Tooltip("category:N", title="Category"),
                            alt.Tooltip("product_count:Q", title="Products"),
                            alt.Tooltip("total_units:Q", title="Total units"),
                        ],
                    )
                    .properties(height=280)
                )
                st.altair_chart(chart1)
            else:
                st.caption("No category data available.")

    with c_row1_right:
        with st.container(border=True):
            st.subheader("Stock availability by category")
            if cat_rows:
                cat_df = pd.DataFrame(cat_rows)
                bars = (
                    alt.Chart(cat_df)
                    .mark_bar(cornerRadiusEnd=4)
                    .encode(
                        x=alt.X("total_units:Q", title="Available units"),
                        y=alt.Y("category:N", sort="-x", title="Category"),
                        color=alt.Color("category:N", legend=None),
                        tooltip=[
                            alt.Tooltip("category:N", title="Category"),
                            alt.Tooltip("total_units:Q", title="Units in stock"),
                            alt.Tooltip("product_count:Q", title="SKU count"),
                        ],
                    )
                )
                labels = bars.mark_text(align="left", dx=4, fontSize=11).encode(
                    text=alt.Text("total_units:Q", format=",d"),
                    color=alt.value("#0F172A"),
                )
                st.altair_chart((bars + labels).properties(height=280))
            else:
                st.caption("No inventory data available.")

    c_row2_left, c_row2_right = st.columns(2)
    with c_row2_left:
        with st.container(border=True):
            st.subheader("Low, medium and high stock distribution")
            dist_df = pd.DataFrame(
                [
                    {"status": "LOW", "products": counts["LOW"]},
                    {"status": "MEDIUM", "products": counts["MEDIUM"]},
                    {"status": "HIGH", "products": counts["HIGH"]},
                ]
            )
            status_scale = alt.Scale(
                domain=["LOW", "MEDIUM", "HIGH"],
                range=["#DC2626", "#D97706", "#16A34A"],
            )
            s_bars = (
                alt.Chart(dist_df)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("status:N", sort=["LOW", "MEDIUM", "HIGH"], title="Stock level"),
                    y=alt.Y("products:Q", title="Number of products"),
                    color=alt.Color("status:N", scale=status_scale, title="Status"),
                    tooltip=[
                        alt.Tooltip("status:N", title="Stock status"),
                        alt.Tooltip("products:Q", title="Product count"),
                    ],
                )
            )
            s_labels = s_bars.mark_text(dy=-6, fontSize=11).encode(
                text=alt.Text("products:Q", format="d"),
                color=alt.value("#0F172A"),
            )
            st.altair_chart((s_bars + s_labels).properties(height=280))

    with c_row2_right:
        with st.container(border=True):
            st.subheader("Weekly stock IN and OUT analysis")
            if weekly_rows:
                w_df = pd.DataFrame(weekly_rows)
                w_df["tx_date"] = pd.to_datetime(w_df["tx_date"]).dt.strftime("%b %d")
                flow_scale = alt.Scale(domain=["IN", "OUT"], range=["#16A34A", "#DC2626"])
                w_chart = (
                    alt.Chart(w_df)
                    .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                    .encode(
                        x=alt.X("tx_date:N", title="Date"),
                        y=alt.Y("total_quantity:Q", title="Units moved"),
                        xOffset="transaction_type:N",
                        color=alt.Color("transaction_type:N", scale=flow_scale, title="Flow"),
                        tooltip=[
                            alt.Tooltip("tx_date:N", title="Date"),
                            alt.Tooltip("transaction_type:N", title="Type"),
                            alt.Tooltip("total_quantity:Q", title="Quantity"),
                        ],
                    )
                    .properties(height=280)
                )
                st.altair_chart(w_chart)
            else:
                st.caption("No stock transactions recorded in the last 7 days.")

    c_row3_left, c_row3_right = st.columns(2)
    with c_row3_left:
        with st.container(border=True):
            st.subheader("Monthly inventory transaction analysis")
            if monthly_rows:
                m_df = pd.DataFrame(monthly_rows)
                flow_scale = alt.Scale(domain=["IN", "OUT"], range=["#1D4ED8", "#D97706"])
                m_chart = (
                    alt.Chart(m_df)
                    .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                    .encode(
                        x=alt.X("month_label:N", sort=alt.SortField("month_key"), title="Month"),
                        y=alt.Y("total_quantity:Q", title="Total units"),
                        xOffset="transaction_type:N",
                        color=alt.Color("transaction_type:N", scale=flow_scale, title="Direction"),
                        tooltip=[
                            alt.Tooltip("month_label:N", title="Month"),
                            alt.Tooltip("transaction_type:N", title="Type"),
                            alt.Tooltip("total_quantity:Q", title="Units"),
                            alt.Tooltip("tx_count:Q", title="Transactions"),
                        ],
                    )
                    .properties(height=280)
                )
                st.altair_chart(m_chart)
            else:
                st.caption("No monthly transaction records available yet.")

    with c_row3_right:
        with st.container(border=True):
            st.subheader("Order status analysis")
            if order_rows:
                o_df = pd.DataFrame(order_rows)
                order_scale = alt.Scale(
                    domain=["Pending", "Processing", "Completed", "Cancelled"],
                    range=["#D97706", "#2563EB", "#16A34A", "#DC2626"],
                )
                o_bars = (
                    alt.Chart(o_df)
                    .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                    .encode(
                        x=alt.X(
                            "order_status:N",
                            sort=["Pending", "Processing", "Completed", "Cancelled"],
                            title="Order status",
                        ),
                        y=alt.Y("order_count:Q", title="Orders"),
                        color=alt.Color("order_status:N", scale=order_scale, title="Status"),
                        tooltip=[
                            alt.Tooltip("order_status:N", title="Status"),
                            alt.Tooltip("order_count:Q", title="Order count"),
                            alt.Tooltip("total_units:Q", title="Total units"),
                        ],
                    )
                )
                o_labels = o_bars.mark_text(dy=-6, fontSize=11).encode(
                    text=alt.Text("order_count:Q", format="d"),
                    color=alt.value("#0F172A"),
                )
                st.altair_chart((o_bars + o_labels).properties(height=280))
            else:
                st.caption("No orders available yet.")

else:
    # Simplified role-scoped dashboard for Employee / Storekeeper
    staff_kpis = get_staff_kpis(user)

    cols = st.columns(4)
    with cols[0]:
        st.metric("Total products", f"{staff_kpis['total_products']:,}", border=True)
    with cols[1]:
        st.metric("Units in warehouse", f"{staff_kpis['total_units']:,}", border=True)
    with cols[2]:
        st.metric("Low-stock alerts", f"{staff_kpis['low_stock_count']:,}", border=True)
    with cols[3]:
        st.metric("Open orders", f"{staff_kpis['open_orders']:,}", border=True)

    with st.container(border=True):
        st.subheader("Stock status alerts")
        with st.container(horizontal=True):
            st.badge(f"LOW: {counts['LOW']}", icon=":material/error:", color="red")
            st.badge(f"MEDIUM: {counts['MEDIUM']}", icon=":material/warning:", color="orange")
            st.badge(f"HIGH: {counts['HIGH']}", icon=":material/check_circle:", color="green")

        low_items = [item for item in stock_items if item["stock_status"] == "LOW"]
        if low_items:
            low_df = pd.DataFrame(low_items)
            low_df["status_indicator"] = low_df["stock_status"].map(format_stock_indicator)
            st.dataframe(
                low_df[
                    [
                        "sku",
                        "name",
                        "category_name",
                        "quantity",
                        "reorder_level",
                        "status_indicator",
                        "warehouse_location",
                    ]
                ],
                column_config={
                    "sku": "SKU",
                    "name": "Product name",
                    "category_name": "Category",
                    "quantity": "Available qty",
                    "reorder_level": "Reorder level",
                    "status_indicator": "Status",
                    "warehouse_location": "Location",
                },
                hide_index=True,
                key="staff_low_stock_df",
            )
        else:
            st.success("All products are currently above their reorder levels.", icon=":material/check_circle:")

    col_left, col_right = st.columns(2)
    with col_left:
        with st.container(border=True):
            st.subheader("Active orders queue")
            open_orders = [
                o for o in list_orders() if o["order_status"] in {"Pending", "Processing"}
            ]
            if role == "employee" and user.get("employee_id"):
                open_orders = [
                    o
                    for o in open_orders
                    if o["assigned_employee_id"] in (None, user["employee_id"])
                ]
            if open_orders:
                odf = pd.DataFrame(open_orders[:15])
                odf["status_badge"] = odf["order_status"].map(format_order_indicator)
                st.dataframe(
                    odf[["order_code", "product_name", "order_quantity", "transaction_type", "status_badge"]],
                    column_config={
                        "order_code": "Order ID",
                        "product_name": "Product",
                        "order_quantity": "Qty",
                        "transaction_type": "Type",
                        "status_badge": "Status",
                    },
                    hide_index=True,
                )
            else:
                st.caption("No open orders pending.")

    with col_right:
        with st.container(border=True):
            st.subheader("Recent stock transactions")
            recent_txs = list_stock_transactions(limit=12)
            if recent_txs:
                tdf = pd.DataFrame(recent_txs)
                st.dataframe(
                    tdf[["sku", "product_name", "transaction_type", "quantity", "performed_by_username", "transaction_timestamp"]],
                    column_config={
                        "sku": "SKU",
                        "product_name": "Product",
                        "transaction_type": "Type",
                        "quantity": "Qty",
                        "performed_by_username": "By",
                        "transaction_timestamp": st.column_config.DatetimeColumn("Timestamp", format="YYYY-MM-DD HH:mm"),
                    },
                    hide_index=True,
                )
            else:
                st.caption("No recent transactions recorded.")
