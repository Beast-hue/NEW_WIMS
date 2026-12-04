"""Inventory Management page: full product CRUD, category management, search, filter, sort."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.auth_service import has_permission
from services.inventory_service import (
    ValidationError,
    create_category,
    create_product,
    delete_category,
    delete_product,
    get_product_by_id,
    list_categories,
    list_products,
    update_category,
    update_product,
)
from services.transaction_service import list_stock_transactions
from utils.ui_helpers import format_stock_indicator, render_stock_badge

user = st.session_state.get("auth_user")
if not user:
    st.warning("Please sign in to continue.")
    st.stop()

if user["role"] not in {"manager", "storekeeper"} and not has_permission(user, "manage_inventory"):
    st.error("Access denied. You do not have permission to manage inventory.", icon=":material/lock:")
    st.stop()


@st.dialog("Confirm product deletion")
def _confirm_delete_product_dialog(product: dict) -> None:
    st.write(
        f"Are you sure you want to permanently delete **{product['name']}** "
        f"(SKU: `{product['sku']}`)?"
    )
    st.caption("Products linked to historical orders or stock transactions cannot be deleted.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Cancel", key="cancel_del_prod"):
            st.rerun()
        if st.button("Delete product", type="primary", icon=":material/delete:", key="confirm_del_prod"):
            try:
                delete_product(product["id"])
                st.toast(f"Deleted {product['name']} ({product['sku']}).", icon=":material/check_circle:")
                st.rerun()
            except ValidationError as exc:
                st.error(str(exc), icon=":material/error:")


categories = list_categories()
cat_options = {c["id"]: c["name"] for c in categories}

tab_catalog, tab_add, tab_categories = st.tabs(
    [
        ":material/inventory_2: Product inventory",
        ":material/add_box: Add product",
        ":material/category: Categories",
    ]
)

with tab_catalog:
    with st.container(border=True):
        f1, f2, f3, f4, f5 = st.columns([2.2, 1.4, 1.3, 1.3, 0.9])
        with f1:
            search_q = st.text_input(
                "Search by product name or SKU",
                placeholder="Search name or SKU...",
                key="inv_search",
            )
        with f2:
            cat_filter_choices = [None] + list(cat_options.keys())
            selected_cat = st.selectbox(
                "Category",
                options=cat_filter_choices,
                format_func=lambda cid: "All categories" if cid is None else cat_options.get(cid, str(cid)),
                key="inv_cat_filter",
            )
        with f3:
            stock_filter = st.selectbox(
                "Stock level",
                options=["ALL", "LOW", "MEDIUM", "HIGH"],
                format_func=lambda s: "All levels" if s == "ALL" else s,
                key="inv_stock_filter",
            )
        with f4:
            sort_by = st.selectbox(
                "Sort by",
                options=["name", "sku", "quantity", "unit_price", "last_updated", "id"],
                format_func=lambda k: {
                    "name": "Product Name",
                    "sku": "SKU",
                    "quantity": "Available Quantity",
                    "unit_price": "Unit Price",
                    "last_updated": "Last Updated",
                    "id": "Product ID",
                }[k],
                key="inv_sort_by",
            )
        with f5:
            sort_dir = st.segmented_control(
                "Order",
                options=["ASC", "DESC"],
                default="ASC",
                key="inv_sort_dir",
            ) or "ASC"

    products = list_products(
        search=search_q,
        category_id=selected_cat,
        stock_status=stock_filter,
        sort_by=sort_by,
        sort_asc=(sort_dir == "ASC"),
    )

    if products:
        df = pd.DataFrame(products)
        df["stock_indicator"] = df["stock_status"].map(format_stock_indicator)

        display_columns = [
            "id",
            "sku",
            "name",
            "category_name",
            "description",
            "quantity",
            "unit_of_measurement",
            "reorder_level",
            "stock_indicator",
            "warehouse_location",
            "unit_price",
            "last_updated",
        ]
        st.dataframe(
            df[display_columns],
            column_config={
                "id": st.column_config.NumberColumn("Product ID", format="%d"),
                "sku": st.column_config.TextColumn("SKU", pinned=True),
                "name": "Product Name",
                "category_name": "Product Category",
                "description": "Product Description",
                "quantity": st.column_config.NumberColumn("Available Qty", format="%d"),
                "unit_of_measurement": "Unit",
                "reorder_level": st.column_config.NumberColumn("Reorder Level", format="%d"),
                "stock_indicator": "Stock Status",
                "warehouse_location": "Warehouse Location",
                "unit_price": st.column_config.NumberColumn("Unit Price", format="$%.2f"),
                "last_updated": st.column_config.DatetimeColumn("Last Updated", format="YYYY-MM-DD HH:mm"),
            },
            hide_index=True,
            key="inventory_master_table",
        )
        st.caption(f"Showing {len(products)} product(s) from MySQL.")

        # Product details, edit, and delete panel
        prod_map = {p["id"]: p for p in products}
        selected_pid = st.selectbox(
            "Select a product to inspect, edit, or delete",
            options=list(prod_map.keys()),
            format_func=lambda pid: f"{prod_map[pid]['sku']} — {prod_map[pid]['name']} ({prod_map[pid]['quantity']} {prod_map[pid]['unit_of_measurement']})",
            key="inv_selected_product_id",
        )
        selected_product = get_product_by_id(selected_pid) if selected_pid else None

        if selected_product:
            det_col, edit_col = st.columns([1.1, 1.4])
            with det_col:
                with st.container(border=True):
                    st.subheader("Complete product details")
                    render_stock_badge(selected_product["stock_status"])
                    st.markdown(f"**{selected_product['name']}** (`{selected_product['sku']}`)")
                    st.write(selected_product.get("description") or "No description provided.")
                    m1, m2 = st.columns(2)
                    m1.metric(
                        "Available quantity",
                        f"{selected_product['quantity']} {selected_product['unit_of_measurement']}",
                    )
                    m2.metric("Unit price", f"${selected_product['unit_price']:,.2f}")
                    st.caption(
                        f"Product ID: {selected_product['id']}  |  Category: {selected_product['category_name']}  |  "
                        f"Reorder level: {selected_product['reorder_level']}"
                    )
                    st.caption(
                        f"Location: {selected_product['warehouse_location']}  |  "
                        f"Stock value: ${selected_product['stock_value']:,.2f}"
                    )
                    st.caption(f"Last updated: {str(selected_product['last_updated'])[:19]}")

                    recent_txs = list_stock_transactions(product_id=selected_product["id"], limit=5)
                    if recent_txs:
                        st.markdown("**Recent movements**")
                        tx_df = pd.DataFrame(recent_txs)
                        st.dataframe(
                            tx_df[["transaction_type", "quantity", "new_quantity", "performed_by_username", "transaction_timestamp"]],
                            column_config={
                                "transaction_type": "Type",
                                "quantity": "Qty",
                                "new_quantity": "Balance",
                                "performed_by_username": "User",
                                "transaction_timestamp": st.column_config.DatetimeColumn("Time", format="MM-DD HH:mm"),
                            },
                            hide_index=True,
                        )

            with edit_col:
                with st.container(border=True):
                    st.subheader("Edit or delete product")
                    with st.form("edit_product_form", border=False):
                        e1, e2 = st.columns(2)
                        with e1:
                            edit_sku = st.text_input("SKU", value=selected_product["sku"])
                            edit_name = st.text_input("Product name", value=selected_product["name"])
                            edit_cat = st.selectbox(
                                "Category",
                                options=list(cat_options.keys()),
                                index=list(cat_options.keys()).index(selected_product["category_id"]),
                                format_func=lambda cid: cat_options[cid],
                            )
                            edit_loc = st.text_input(
                                "Warehouse location", value=selected_product["warehouse_location"]
                            )
                        with e2:
                            edit_qty = st.number_input(
                                "Available quantity",
                                min_value=0,
                                value=int(selected_product["quantity"]),
                                step=1,
                            )
                            edit_uom = st.text_input(
                                "Unit of measurement", value=selected_product["unit_of_measurement"]
                            )
                            edit_reorder = st.number_input(
                                "Reorder level",
                                min_value=0,
                                value=int(selected_product["reorder_level"]),
                                step=1,
                            )
                            edit_price = st.number_input(
                                "Unit price ($)",
                                min_value=0.0,
                                value=float(selected_product["unit_price"]),
                                step=0.5,
                                format="%.2f",
                            )
                        edit_desc = st.text_area(
                            "Product description",
                            value=selected_product.get("description") or "",
                            height=80,
                        )
                        save_edit = st.form_submit_button(
                            "Save changes",
                            type="primary",
                            icon=":material/save:",
                            width="stretch",
                        )

                    if save_edit:
                        try:
                            update_product(
                                product_id=selected_product["id"],
                                sku=edit_sku,
                                name=edit_name,
                                category_id=edit_cat,
                                description=edit_desc,
                                quantity=int(edit_qty),
                                unit_of_measurement=edit_uom,
                                reorder_level=int(edit_reorder),
                                warehouse_location=edit_loc,
                                unit_price=float(edit_price),
                            )
                            st.toast(f"Updated {edit_name}.", icon=":material/check_circle:")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(str(exc), icon=":material/error:")

                    if st.button(
                        "Delete selected product",
                        icon=":material/delete:",
                        key="open_del_prod_dialog",
                    ):
                        _confirm_delete_product_dialog(selected_product)
    else:
        st.info("No products match the current search or filters.", icon=":material/search_off:")

with tab_add:
    with st.container(border=True):
        st.subheader("Add a new product")
        if not cat_options:
            st.warning("Create at least one category in the Categories tab before adding products.")
        else:
            with st.form("add_product_form", border=False, clear_on_submit=True):
                a1, a2 = st.columns(2)
                with a1:
                    new_sku = st.text_input("SKU *", placeholder="e.g. SKU-EL-105")
                    new_name = st.text_input("Product name *", placeholder="e.g. Thermal Barcode Printer")
                    new_cat = st.selectbox(
                        "Product category *",
                        options=list(cat_options.keys()),
                        format_func=lambda cid: cat_options[cid],
                    )
                    new_loc = st.text_input("Warehouse location *", placeholder="e.g. Zone A - Rack 04")
                with a2:
                    new_qty = st.number_input("Initial available quantity", min_value=0, value=0, step=1)
                    new_uom = st.text_input("Unit of measurement", value="pcs", placeholder="pcs, boxes, kg, rolls")
                    new_reorder = st.number_input("Reorder level", min_value=0, value=10, step=1)
                    new_price = st.number_input("Unit price ($)", min_value=0.0, value=0.0, step=0.5, format="%.2f")
                new_desc = st.text_area("Product description", placeholder="Optional specification or notes", height=80)
                add_submitted = st.form_submit_button(
                    "Create product",
                    type="primary",
                    icon=":material/add:",
                    width="stretch",
                )

            if add_submitted:
                try:
                    create_product(
                        sku=new_sku,
                        name=new_name,
                        category_id=new_cat,
                        description=new_desc,
                        quantity=int(new_qty),
                        unit_of_measurement=new_uom,
                        reorder_level=int(new_reorder),
                        warehouse_location=new_loc,
                        unit_price=float(new_price),
                        created_by_user_id=user["user_id"],
                    )
                    st.toast(f"Product '{new_name}' added to inventory.", icon=":material/check_circle:")
                    st.rerun()
                except ValidationError as exc:
                    st.error(str(exc), icon=":material/error:")

with tab_categories:
    c_left, c_right = st.columns([1.3, 1])
    with c_left:
        with st.container(border=True):
            st.subheader("Product categories")
            if categories:
                cat_df = pd.DataFrame(categories)
                st.dataframe(
                    cat_df[["id", "name", "description", "product_count", "total_units"]],
                    column_config={
                        "id": "ID",
                        "name": "Category name",
                        "description": "Description",
                        "product_count": "Products",
                        "total_units": "Total units",
                    },
                    hide_index=True,
                )
            else:
                st.caption("No categories defined yet.")

    with c_right:
        with st.container(border=True):
            st.subheader("Add category")
            with st.form("add_category_form", border=False, clear_on_submit=True):
                cat_name = st.text_input("Category name *", placeholder="e.g. Cold Chain Supplies")
                cat_desc = st.text_input("Description", placeholder="Short summary")
                if st.form_submit_button("Add category", type="primary", icon=":material/add:", width="stretch"):
                    try:
                        create_category(cat_name, cat_desc)
                        st.toast(f"Category '{cat_name}' created.", icon=":material/check_circle:")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))

        if categories:
            with st.container(border=True):
                st.subheader("Edit or remove category")
                sel_cid = st.selectbox(
                    "Select category",
                    options=[c["id"] for c in categories],
                    format_func=lambda cid: cat_options[cid],
                    key="edit_cat_select",
                )
                cur_cat = next(c for c in categories if c["id"] == sel_cid)
                with st.form("edit_cat_form", border=False):
                    upd_cname = st.text_input("Category name", value=cur_cat["name"])
                    upd_cdesc = st.text_input("Description", value=cur_cat.get("description") or "")
                    if st.form_submit_button("Update category", icon=":material/save:", width="stretch"):
                        try:
                            update_category(sel_cid, upd_cname, upd_cdesc)
                            st.toast("Category updated.", icon=":material/check_circle:")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(str(exc))
                if st.button("Delete category", icon=":material/delete:", key="del_cat_btn"):
                    try:
                        delete_category(sel_cid)
                        st.toast("Category deleted.", icon=":material/check_circle:")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(str(exc))
