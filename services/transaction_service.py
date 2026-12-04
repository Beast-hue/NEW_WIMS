"""Atomic stock IN/OUT transactions, customers, and customer/supplier order management."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from mysql.connector import IntegrityError

from database.db import fetch_all, fetch_one, get_connection
from services.inventory_service import ValidationError


class InsufficientStockError(ValidationError):
    """Raised when a Stock OUT request exceeds available inventory."""


def record_stock_movement(
    product_id: int,
    transaction_type: str,
    quantity: int,
    performed_by_user_id: int,
    notes: str = "",
    order_id: int | None = None,
) -> dict[str, Any]:
    """Atomically apply Stock IN or Stock OUT with row-level locking and non-negative validation."""
    tx_type = transaction_type.strip().upper()
    if tx_type not in {"IN", "OUT"}:
        raise ValidationError("Transaction type must be 'IN' or 'OUT'.")
    if quantity <= 0:
        raise ValidationError("Transaction quantity must be greater than zero.")

    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT id, sku, name, quantity FROM products WHERE id = %s FOR UPDATE",
                (product_id,),
            )
            product = cursor.fetchone()
            if not product:
                raise ValidationError("Selected product was not found.")

            prev_qty = int(product["quantity"])
            if tx_type == "IN":
                new_qty = prev_qty + int(quantity)
            else:
                if int(quantity) > prev_qty:
                    raise InsufficientStockError(
                        f"Stock OUT rejected for {product['name']} ({product['sku']}): "
                        f"requested {quantity}, but only {prev_qty} available."
                    )
                new_qty = prev_qty - int(quantity)

            cursor.execute(
                "UPDATE products SET quantity = %s WHERE id = %s",
                (new_qty, product_id),
            )
            cursor.execute(
                """
                INSERT INTO stock_transactions (
                    product_id, transaction_type, quantity, previous_quantity,
                    new_quantity, performed_by_user_id, order_id, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    product_id,
                    tx_type,
                    int(quantity),
                    prev_qty,
                    new_qty,
                    performed_by_user_id,
                    order_id,
                    notes.strip() or None,
                ),
            )
            tx_id = cursor.lastrowid
            conn.commit()
            return {
                "transaction_id": tx_id,
                "product_id": product_id,
                "sku": product["sku"],
                "product_name": product["name"],
                "transaction_type": tx_type,
                "quantity": int(quantity),
                "previous_quantity": prev_qty,
                "new_quantity": new_qty,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()


def list_stock_transactions(
    search: str = "",
    tx_type: str = "ALL",
    product_id: int | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    """List stock transactions joined with product, user, and optional order code."""
    where_clauses: list[str] = []
    params: list[Any] = []

    clean_search = search.strip()
    if clean_search:
        where_clauses.append(
            "(p.name LIKE %s OR p.sku LIKE %s OR u.username LIKE %s OR u.full_name LIKE %s OR o.order_code LIKE %s)"
        )
        like_term = f"%{clean_search}%"
        params.extend([like_term] * 5)

    if tx_type in {"IN", "OUT"}:
        where_clauses.append("st.transaction_type = %s")
        params.append(tx_type)

    if product_id is not None:
        where_clauses.append("st.product_id = %s")
        params.append(product_id)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    params.append(int(limit))

    return fetch_all(
        f"""
        SELECT st.id, st.product_id, p.sku, p.name AS product_name,
               st.transaction_type, st.quantity, st.previous_quantity, st.new_quantity,
               st.performed_by_user_id, u.username AS performed_by_username,
               u.full_name AS performed_by_name, u.role AS performed_by_role,
               st.order_id, o.order_code, st.notes, st.transaction_timestamp
        FROM stock_transactions st
        JOIN products p ON p.id = st.product_id
        JOIN users u ON u.id = st.performed_by_user_id
        LEFT JOIN orders o ON o.id = st.order_id
        {where_sql}
        ORDER BY st.transaction_timestamp DESC, st.id DESC
        LIMIT %s
        """,
        params,
    )


def list_customers() -> list[dict[str, Any]]:
    """Return all customers ordered by name."""
    return fetch_all(
        "SELECT id, customer_code, name, email, phone, address, created_at FROM customers ORDER BY name ASC"
    )


def create_customer(name: str, email: str = "", phone: str = "", address: str = "") -> int:
    """Create a new customer with an auto-generated unique customer code."""
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("Customer name is required.")

    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_num FROM customers")
            next_num = int(cursor.fetchone()["next_num"])
            code = f"CUST-{next_num:03d}"
            while True:
                cursor.execute("SELECT id FROM customers WHERE customer_code = %s", (code,))
                if not cursor.fetchone():
                    break
                next_num += 1
                code = f"CUST-{next_num:03d}"

            cursor.execute(
                """
                INSERT INTO customers (customer_code, name, email, phone, address)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    code,
                    clean_name,
                    email.strip() or None,
                    phone.strip() or None,
                    address.strip() or None,
                ),
            )
            conn.commit()
            return cursor.lastrowid
        finally:
            cursor.close()


def _generate_order_code(cursor: Any) -> str:
    year = datetime.now().year
    cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_num FROM orders")
    next_num = int(cursor.fetchone()["next_num"])
    code = f"ORD-{year}-{next_num:04d}"
    while True:
        cursor.execute("SELECT id FROM orders WHERE order_code = %s", (code,))
        if not cursor.fetchone():
            return code
        next_num += 1
        code = f"ORD-{year}-{next_num:04d}"


def list_orders(
    search: str = "",
    status: str = "ALL",
    date_from: date | None = None,
    date_to: date | None = None,
) -> list[dict[str, Any]]:
    """List customer and supplier orders with search, status, and date filters."""
    where_clauses: list[str] = []
    params: list[Any] = []

    clean_search = search.strip()
    if clean_search:
        where_clauses.append(
            "(o.order_code LIKE %s OR c.name LIKE %s OR o.counterparty_name LIKE %s OR c.customer_code LIKE %s)"
        )
        like_term = f"%{clean_search}%"
        params.extend([like_term] * 4)

    if status and status != "ALL":
        where_clauses.append("o.order_status = %s")
        params.append(status)

    if date_from is not None:
        where_clauses.append("DATE(o.order_date) >= %s")
        params.append(date_from)

    if date_to is not None:
        where_clauses.append("DATE(o.order_date) <= %s")
        params.append(date_to)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    return fetch_all(
        f"""
        SELECT o.id, o.order_code,
               COALESCE(c.customer_code, 'SUPPLIER') AS customer_code,
               COALESCE(c.name, o.counterparty_name, 'Supplier Shipment') AS customer_name,
               o.customer_id,
               o.product_id, p.name AS product_name, p.sku AS product_sku,
               p.quantity AS available_stock,
               o.order_quantity, o.order_date, o.order_status,
               o.assigned_employee_id,
               COALESCE(CONCAT(e.full_name, ' (', e.employee_code, ')'), 'Unassigned') AS assigned_employee,
               o.transaction_type, o.notes, o.stock_applied,
               u.username AS created_by_username
        FROM orders o
        JOIN products p ON p.id = o.product_id
        LEFT JOIN customers c ON c.id = o.customer_id
        LEFT JOIN employees e ON e.id = o.assigned_employee_id
        LEFT JOIN users u ON u.id = o.created_by_user_id
        {where_sql}
        ORDER BY o.order_date DESC, o.id DESC
        """,
        params,
    )


def create_order(
    customer_id: int | None,
    product_id: int,
    order_quantity: int,
    order_status: str,
    assigned_employee_id: int | None,
    transaction_type: str,
    performed_by_user_id: int,
    counterparty_name: str = "",
    notes: str = "",
    order_code: str = "",
) -> dict[str, Any]:
    """Create an order and automatically apply inventory update if status is Completed."""
    if order_quantity <= 0:
        raise ValidationError("Order quantity must be greater than zero.")
    if order_status not in {"Pending", "Processing", "Completed", "Cancelled"}:
        raise ValidationError("Invalid order status.")
    if transaction_type not in {"Stock OUT", "Stock IN"}:
        raise ValidationError("Transaction type must be 'Stock OUT' or 'Stock IN'.")
    if transaction_type == "Stock OUT" and customer_id is None and not counterparty_name.strip():
        raise ValidationError("Please select a customer for Stock OUT orders.")

    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(
                "SELECT id, sku, name, quantity FROM products WHERE id = %s FOR UPDATE",
                (product_id,),
            )
            product = cursor.fetchone()
            if not product:
                raise ValidationError("Selected product does not exist.")

            final_code = order_code.strip().upper() or _generate_order_code(cursor)

            customer_name_snapshot = counterparty_name.strip()
            if customer_id is not None and not customer_name_snapshot:
                cursor.execute("SELECT name FROM customers WHERE id = %s", (customer_id,))
                cust = cursor.fetchone()
                if cust:
                    customer_name_snapshot = cust["name"]

            apply_now = order_status == "Completed"
            prev_qty = int(product["quantity"])
            new_qty = prev_qty
            if apply_now:
                if transaction_type == "Stock OUT":
                    if order_quantity > prev_qty:
                        raise InsufficientStockError(
                            f"Cannot complete order: requested {order_quantity} units of "
                            f"{product['name']} ({product['sku']}), but only {prev_qty} available."
                        )
                    new_qty = prev_qty - int(order_quantity)
                else:
                    new_qty = prev_qty + int(order_quantity)

            cursor.execute(
                """
                INSERT INTO orders (
                    order_code, customer_id, product_id, order_quantity, order_date,
                    order_status, assigned_employee_id, transaction_type,
                    counterparty_name, notes, stock_applied, created_by_user_id
                )
                VALUES (%s, %s, %s, %s, NOW(), %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    final_code,
                    customer_id,
                    product_id,
                    int(order_quantity),
                    order_status,
                    assigned_employee_id,
                    transaction_type,
                    customer_name_snapshot or None,
                    notes.strip() or None,
                    1 if apply_now else 0,
                    performed_by_user_id,
                ),
            )
            order_id = cursor.lastrowid

            if apply_now:
                cursor.execute(
                    "UPDATE products SET quantity = %s WHERE id = %s",
                    (new_qty, product_id),
                )
                tx_dir = "OUT" if transaction_type == "Stock OUT" else "IN"
                cursor.execute(
                    """
                    INSERT INTO stock_transactions (
                        product_id, transaction_type, quantity, previous_quantity,
                        new_quantity, performed_by_user_id, order_id, notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        product_id,
                        tx_dir,
                        int(order_quantity),
                        prev_qty,
                        new_qty,
                        performed_by_user_id,
                        order_id,
                        f"Order {final_code} completed",
                    ),
                )

            conn.commit()
            return {"order_id": order_id, "order_code": final_code, "stock_applied": apply_now}
        except IntegrityError as exc:
            conn.rollback()
            raise ValidationError(f"Order code already exists or invalid reference: {exc}") from exc
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()


def update_order_status(
    order_id: int,
    new_status: str,
    performed_by_user_id: int,
    assigned_employee_id: int | None = None,
) -> dict[str, Any]:
    """Update order status and apply inventory movement atomically upon Completion."""
    if new_status not in {"Pending", "Processing", "Completed", "Cancelled"}:
        raise ValidationError("Invalid order status.")

    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute("SELECT * FROM orders WHERE id = %s FOR UPDATE", (order_id,))
            order = cursor.fetchone()
            if not order:
                raise ValidationError("Order not found.")

            current_status = order["order_status"]
            if current_status in {"Completed", "Cancelled"} and new_status != current_status:
                raise ValidationError(
                    f"Order {order['order_code']} is already {current_status} and cannot be changed to {new_status}."
                )

            stock_applied = bool(order["stock_applied"])
            applied_now = False

            if new_status == "Completed" and not stock_applied:
                cursor.execute(
                    "SELECT id, sku, name, quantity FROM products WHERE id = %s FOR UPDATE",
                    (order["product_id"],),
                )
                product = cursor.fetchone()
                prev_qty = int(product["quantity"])
                qty = int(order["order_quantity"])

                if order["transaction_type"] == "Stock OUT":
                    if qty > prev_qty:
                        raise InsufficientStockError(
                            f"Cannot complete order {order['order_code']}: requested {qty} units of "
                            f"{product['name']} ({product['sku']}), but only {prev_qty} available."
                        )
                    new_qty = prev_qty - qty
                    tx_dir = "OUT"
                else:
                    new_qty = prev_qty + qty
                    tx_dir = "IN"

                cursor.execute(
                    "UPDATE products SET quantity = %s WHERE id = %s",
                    (new_qty, product["id"]),
                )
                cursor.execute(
                    """
                    INSERT INTO stock_transactions (
                        product_id, transaction_type, quantity, previous_quantity,
                        new_quantity, performed_by_user_id, order_id, notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        product["id"],
                        tx_dir,
                        qty,
                        prev_qty,
                        new_qty,
                        performed_by_user_id,
                        order_id,
                        f"Order {order['order_code']} marked Completed",
                    ),
                )
                stock_applied = True
                applied_now = True

            emp_to_save = (
                assigned_employee_id
                if assigned_employee_id is not None
                else order["assigned_employee_id"]
            )
            cursor.execute(
                """
                UPDATE orders
                SET order_status = %s,
                    assigned_employee_id = %s,
                    stock_applied = %s
                WHERE id = %s
                """,
                (new_status, emp_to_save, 1 if stock_applied else 0, order_id),
            )
            conn.commit()
            return {
                "order_code": order["order_code"],
                "new_status": new_status,
                "stock_updated": applied_now,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            cursor.close()
