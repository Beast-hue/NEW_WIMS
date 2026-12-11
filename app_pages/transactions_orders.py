"""Stock Transactions and Customer/Supplier Orders page."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import streamlit as st

from services.auth_service import has_permission
from services.inventory_service import ValidationError, list_products
from services.transaction_service import (
    InsufficientStockError,
    create_customer,
    create_order,
    list_customers,
    list_orders,
    list_stock_transactions,
    record_stock_movement,
    update_order_status,
)
from services.user_service import list_employees_for_assignment
from utils.ui_helpers import format_order_indicator

user = st.session_state.get("auth_user")
if not user:
    st.warning("Please sign in to continue.")
    st.stop()

if user["role"] not in {"manager", "storekeeper"} and not has_permission(user, "manage_orders"):
    st.error("Access denied. You do not have permission to manage orders or stock transactions.", icon=":material/lock:")
    st.stop()

products = list_products(sort_by="name", sort_asc=True)
product_map = {p["id"]: p for p in products}
customers = list_customers()
customer_map = {c["id"]: c for c in customers}
employees = list_employees_for_assignment()
emp_map = {e["employee_id"]: e for e in employees}

tab_orders, tab_stock = st.tabs(
    [
        ":material/local_shipping: Customer & supplier orders",
        ":material/swap_horiz: Stock IN / OUT & transaction history",
    ]
)

with tab_orders:
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2.2, 1.3, 1.1, 1.1])
        with f1:
            order_search = st.text_input(
                "Search by Order ID or Customer Name",
                placeholder="e.g. ORD-2026-0001 or Apex Retail...",
                key="ord_search",
            )
        with f2:
            status_filter = st.selectbox(
                "Order status",
                options=["ALL", "Pending", "Processing", "Completed", "Cancelled"],
                format_func=lambda s: "All statuses" if s == "ALL" else s,
                key="ord_status_filter",
            )
        with f3:
            use_date_filter = st.checkbox("Filter by date", value=False, key="ord_use_date")
            date_from = (
                st.date_input("From", value=date.today() - timedelta(days=30), key="ord_from")
                if use_date_filter
                else None
            )
        with f4:
            if not use_date_filter:
                st.space("small")
            date_to = (
                st.date_input("To", value=date.today(), key="ord_to")
                if use_date_filter
                else None
            )

    orders = list_orders(
        search=order_search,
        status=status_filter,
        date_from=date_from,
        date_to=date_to,
    )

    if orders:
        odf = pd.DataFrame(orders)
        odf["status_display"] = odf["order_status"].map(format_order_indicator)
        st.dataframe(
            odf[
                [
                    "order_code",
                    "customer_name",
                    "customer_code",
                    "product_name",
                    "product_sku",
                    "order_quantity",
                    "order_date",
                    "status_display",
                    "assigned_employee",
                    "transaction_type",
                ]
            ],
            column_config={
                "order_code": st.column_config.TextColumn("Order ID", pinned=True),
                "customer_name": "Customer / Counterparty",
                "customer_code": "Customer ID",
                "product_name": "Product Name",
                "product_sku": "Product SKU",
                "order_quantity": st.column_config.NumberColumn("Order Qty", format="%d"),
                "order_date": st.column_config.DatetimeColumn("Order Date", format="YYYY-MM-DD HH:mm"),
                "status_display": "Order Status",
                "assigned_employee": "Assigned Employee",
                "transaction_type": "Transaction Type",
            },
            hide_index=True,
            key="orders_table",
        )
        st.caption(f"Displaying {len(orders)} order(s).")
    else:
        st.info("No orders match the current filters.", icon=":material/search_off:")

    col_update, col_create = st.columns([1, 1.3])
    with col_update:
        with st.container(border=True):
            st.subheader("Update order status")
            updatable = [o for o in orders if o["order_status"] in {"Pending", "Processing"}]
            if updatable:
                ord_choice_map = {o["id"]: o for o in updatable}
                selected_oid = st.selectbox(
                    "Select open order",
                    options=list(ord_choice_map.keys()),
                    format_func=lambda oid: (
                        f"{ord_choice_map[oid]['order_code']} — {ord_choice_map[oid]['product_name']} "
                        f"({ord_choice_map[oid]['order_quantity']} units, {ord_choice_map[oid]['order_status']})"
                    ),
                    key="upd_order_select",
                )
                cur_ord = ord_choice_map[selected_oid]
                st.caption(
                    f"Type: **{cur_ord['transaction_type']}**  |  "
                    f"Available stock: **{cur_ord['available_stock']}**  |  "
                    f"Customer: **{cur_ord['customer_name']}**"
                )
                with st.form("update_order_status_form", border=False):
                    status_opts = ["Pending", "Processing", "Completed", "Cancelled"]
                    new_status = st.selectbox(
                        "New status",
                        options=status_opts,
                        index=status_opts.index(cur_ord["order_status"]),
                    )
                    emp_choices = [None] + list(emp_map.keys())
                    cur_emp_idx = (
                        emp_choices.index(cur_ord["assigned_employee_id"])
                        if cur_ord["assigned_employee_id"] in emp_choices
                        else 0
                    )
                    new_emp = st.selectbox(
                        "Assigned employee",
                        options=emp_choices,
                        index=cur_emp_idx,
                        format_func=lambda eid: "Unassigned" if eid is None else f"{emp_map[eid]['full_name']} ({emp_map[eid]['employee_code']})",
                    )
                    if st.form_submit_button("Apply status update", type="primary", icon=":material/save:", width="stretch"):
                        try:
                            res = update_order_status(
                                order_id=selected_oid,
                                new_status=new_status,
                                performed_by_user_id=user["user_id"],
                                assigned_employee_id=new_emp,
                            )
                            note = " and inventory updated." if res["stock_updated"] else "."
                            st.toast(f"Order {res['order_code']} updated to {new_status}{note}", icon=":material/check_circle:")
                            st.rerun()
                        except InsufficientStockError as exc:
                            st.error(str(exc), icon=":material/warning:")
                        except ValidationError as exc:
                            st.error(str(exc), icon=":material/error:")
            else:
                st.caption("No Pending or Processing orders in the current view.")

    with col_create:
        with st.container(border=True):
            hdr_left, hdr_right = st.columns([2, 1], vertical_alignment="center")
            with hdr_left:
                st.subheader("Create order / shipment")
            with hdr_right:
                with st.popover("New customer", icon=":material/person_add:", width="stretch"):
                    with st.form("quick_customer_form", border=False, clear_on_submit=True):
                        c_name = st.text_input("Customer name *")
                        c_email = st.text_input("Email")
                        c_phone = st.text_input("Phone")
                        c_addr = st.text_input("Address")
                        if st.form_submit_button("Save customer", type="primary", width="stretch"):
                            try:
                                create_customer(c_name, c_email, c_phone, c_addr)
                                st.toast(f"Customer '{c_name}' added.", icon=":material/check_circle:")
                                st.rerun()
                            except ValidationError as exc:
                                st.error(str(exc))

            if not products:
                st.warning("Add products in Inventory Management before creating orders.")
            else:
                with st.form("create_order_form", border=False, clear_on_submit=True):
                    tx_type_ord = st.segmented_control(
                        "Order transaction type",
                        options=["Stock OUT", "Stock IN"],
                        default="Stock OUT",
                    ) or "Stock OUT"
                    o1, o2 = st.columns(2)
                    with o1:
                        sel_prod = st.selectbox(
                            "Product *",
                            options=list(product_map.keys()),
                            format_func=lambda pid: (
                                f"{product_map[pid]['sku']} — {product_map[pid]['name']} "
                                f"(Avail: {product_map[pid]['quantity']})"
                            ),
                        )
                        if tx_type_ord == "Stock OUT":
                            cust_choices = list(customer_map.keys())
                            sel_cust = (
                                st.selectbox(
                                    "Customer *",
                                    options=cust_choices,
                                    format_func=lambda cid: f"{customer_map[cid]['customer_code']} — {customer_map[cid]['name']}",
                                )
                                if cust_choices
                                else None
                            )
                            supplier_name = ""
                        else:
                            sel_cust = None
                            supplier_name = st.text_input("Supplier name *", placeholder="e.g. Global Packaging Co.")
                    with o2:
                        ord_qty = st.number_input("Order quantity *", min_value=1, value=1, step=1)
                        ord_status = st.selectbox(
                            "Initial status",
                            options=["Pending", "Processing", "Completed"],
                        )
                    emp_choices_new = [None] + list(emp_map.keys())
                    sel_emp = st.selectbox(
                        "Assign employee",
                        options=emp_choices_new,
                        format_func=lambda eid: "Unassigned" if eid is None else f"{emp_map[eid]['full_name']} ({emp_map[eid]['employee_code']})",
                    )
                    ord_notes = st.text_input("Notes", placeholder="Dispatch or shipment instructions")
                    if st.form_submit_button("Create order", type="primary", icon=":material/add_shopping_cart:", width="stretch"):
                        try:
                            res = create_order(
                                customer_id=sel_cust,
                                product_id=sel_prod,
                                order_quantity=int(ord_qty),
                                order_status=ord_status,
                                assigned_employee_id=sel_emp,
                                transaction_type=tx_type_ord,
                                performed_by_user_id=user["user_id"],
                                counterparty_name=supplier_name,
                                notes=ord_notes,
                            )
                            st.toast(f"Order {res['order_code']} created.", icon=":material/check_circle:")
                            st.rerun()
                        except InsufficientStockError as exc:
                            st.error(str(exc), icon=":material/warning:")
                        except ValidationError as exc:
                            st.error(str(exc), icon=":material/error:")

with tab_stock:
    s_left, s_right = st.columns([1, 1.8])
    with s_left:
        with st.container(border=True):
            st.subheader("Record stock IN / OUT")
            if not products:
                st.warning("No products available.")
            else:
                with st.form("stock_movement_form", border=False, clear_on_submit=True):
                    tx_prod_id = st.selectbox(
                        "Product *",
                        options=list(product_map.keys()),
                        format_func=lambda pid: (
                            f"{product_map[pid]['sku']} — {product_map[pid]['name']} "
                            f"(In stock: {product_map[pid]['quantity']} {product_map[pid]['unit_of_measurement']})"
                        ),
                    )
                    tx_dir = st.segmented_control(
                        "Transaction type *",
                        options=["IN", "OUT"],
                        default="IN",
                    ) or "IN"
                    tx_qty = st.number_input("Quantity *", min_value=1, value=1, step=1)
                    tx_notes = st.text_area("Notes / reference", placeholder="Supplier batch, dock, or reason", height=75)
                    if st.form_submit_button(
                        "Record stock transaction",
                        type="primary",
                        icon=":material/check:",
                        width="stretch",
                    ):
                        try:
                            res = record_stock_movement(
                                product_id=tx_prod_id,
                                transaction_type=tx_dir,
                                quantity=int(tx_qty),
                                performed_by_user_id=user["user_id"],
                                notes=tx_notes,
                            )
                            st.toast(
                                f"Stock {res['transaction_type']} recorded: {res['product_name']} "
                                f"({res['previous_quantity']} → {res['new_quantity']}).",
                                icon=":material/check_circle:",
                            )
                            st.rerun()
                        except InsufficientStockError as exc:
                            st.error(str(exc), icon=":material/warning:")
                        except ValidationError as exc:
                            st.error(str(exc), icon=":material/error:")

    with s_right:
        with st.container(border=True):
            st.subheader("Transaction history")
            h1, h2 = st.columns([2, 1])
            with h1:
                tx_search = st.text_input(
                    "Search transactions",
                    placeholder="Product, SKU, username, or Order ID...",
                    key="tx_hist_search",
                )
            with h2:
                tx_type_filter = st.selectbox(
                    "Filter type",
                    options=["ALL", "IN", "OUT"],
                    key="tx_hist_type",
                )

            history = list_stock_transactions(search=tx_search, tx_type=tx_type_filter, limit=250)
            if history:
                hdf = pd.DataFrame(history)
                hdf["performed_by"] = hdf.apply(
                    lambda r: f"{r['performed_by_name']} ({r['performed_by_username']})", axis=1
                )
                hdf["direction"] = hdf["transaction_type"].map(
                    lambda t: "🟢 IN" if t == "IN" else "🔴 OUT"
                )
                st.dataframe(
                    hdf[
                        [
                            "id",
                            "sku",
                            "product_name",
                            "direction",
                            "quantity",
                            "previous_quantity",
                            "new_quantity",
                            "performed_by",
                            "order_code",
                            "notes",
                            "transaction_timestamp",
                        ]
                    ],
                    column_config={
                        "id": "Tx ID",
                        "sku": "SKU",
                        "product_name": "Product",
                        "direction": "Type",
                        "quantity": st.column_config.NumberColumn("Qty", format="%d"),
                        "previous_quantity": st.column_config.NumberColumn("Prev Qty", format="%d"),
                        "new_quantity": st.column_config.NumberColumn("New Qty", format="%d"),
                        "performed_by": "Performed By",
                        "order_code": "Order Ref",
                        "notes": "Notes",
                        "transaction_timestamp": st.column_config.DatetimeColumn("Timestamp", format="YYYY-MM-DD HH:mm:ss"),
                    },
                    hide_index=True,
                    key="tx_history_df",
                )
            else:
                st.info("No stock transactions match your filters.", icon=":material/history:")
