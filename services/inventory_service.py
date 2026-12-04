"""Inventory, category, product, and stock-threshold business logic."""

from __future__ import annotations

from typing import Any

from mysql.connector import IntegrityError

from database.db import execute_write, fetch_all, fetch_one, get_connection
from utils.security import sanitize_code


class ValidationError(ValueError):
    """Raised when user input violates domain rules."""


def get_stock_threshold_settings() -> dict[str, Any]:
    """Load configurable LOW/MEDIUM/HIGH threshold settings from MySQL."""
    rows = fetch_all("SELECT setting_key, setting_value FROM system_settings")
    raw = {row["setting_key"]: row["setting_value"] for row in rows}
    try:
        medium_multiplier = max(1.1, float(raw.get("medium_multiplier", "2.0")))
    except ValueError:
        medium_multiplier = 2.0
    try:
        medium_min_buffer = max(1, int(raw.get("medium_min_buffer", "5")))
    except ValueError:
        medium_min_buffer = 5
    return {
        "low_stock_rule": raw.get("low_stock_rule", "lte_reorder"),
        "medium_multiplier": medium_multiplier,
        "medium_min_buffer": medium_min_buffer,
        "auto_reports_enabled": raw.get("auto_reports_enabled", "1") == "1",
    }


def update_stock_threshold_settings(medium_multiplier: float, medium_min_buffer: int) -> None:
    """Persist configurable stock status thresholds."""
    if medium_multiplier < 1.1 or medium_multiplier > 10.0:
        raise ValidationError("Medium multiplier must be between 1.1 and 10.0.")
    if medium_min_buffer < 1 or medium_min_buffer > 10000:
        raise ValidationError("Minimum medium buffer must be between 1 and 10,000 units.")

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            for key, val in (
                ("medium_multiplier", f"{medium_multiplier:.2f}"),
                ("medium_min_buffer", str(int(medium_min_buffer))),
            ):
                cursor.execute(
                    """
                    INSERT INTO system_settings (setting_key, setting_value)
                    VALUES (%s, %s)
                    ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                    """,
                    (key, val),
                )
            conn.commit()
        finally:
            cursor.close()


def compute_stock_status(
    quantity: int,
    reorder_level: int,
    settings: dict[str, Any] | None = None,
) -> str:
    """Classify stock into LOW, MEDIUM, or HIGH using configurable thresholds."""
    cfg = settings or get_stock_threshold_settings()
    if quantity <= reorder_level:
        return "LOW"
    medium_ceiling = max(
        int(round(reorder_level * cfg["medium_multiplier"])),
        reorder_level + int(cfg["medium_min_buffer"]),
    )
    if quantity <= medium_ceiling:
        return "MEDIUM"
    return "HIGH"


def list_categories() -> list[dict[str, Any]]:
    """Return all product categories with product counts and total units."""
    return fetch_all(
        """
        SELECT c.id, c.name, c.description, c.created_at,
               COUNT(p.id) AS product_count,
               COALESCE(SUM(p.quantity), 0) AS total_units
        FROM categories c
        LEFT JOIN products p ON p.category_id = c.id
        GROUP BY c.id, c.name, c.description, c.created_at
        ORDER BY c.name ASC
        """
    )


def create_category(name: str, description: str = "") -> int:
    """Create a new product category."""
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("Category name is required.")
    try:
        return execute_write(
            "INSERT INTO categories (name, description) VALUES (%s, %s)",
            (clean_name, description.strip() or None),
        )
    except IntegrityError as exc:
        raise ValidationError(f"Category '{clean_name}' already exists.") from exc


def update_category(category_id: int, name: str, description: str = "") -> None:
    """Update an existing category."""
    clean_name = name.strip()
    if not clean_name:
        raise ValidationError("Category name is required.")
    try:
        execute_write(
            "UPDATE categories SET name = %s, description = %s WHERE id = %s",
            (clean_name, description.strip() or None, category_id),
        )
    except IntegrityError as exc:
        raise ValidationError(f"Category '{clean_name}' already exists.") from exc


def delete_category(category_id: int) -> None:
    """Delete a category only if no products belong to it."""
    usage = fetch_one(
        "SELECT COUNT(*) AS cnt FROM products WHERE category_id = %s",
        (category_id,),
    )
    if usage and usage["cnt"] > 0:
        raise ValidationError(
            "Cannot delete this category because products are currently assigned to it."
        )
    execute_write("DELETE FROM categories WHERE id = %s", (category_id,))


def list_products(
    search: str = "",
    category_id: int | None = None,
    stock_status: str = "ALL",
    sort_by: str = "name",
    sort_asc: bool = True,
) -> list[dict[str, Any]]:
    """Query products from MySQL and apply stock-status calculation, search, and sorting."""
    settings = get_stock_threshold_settings()
    where_clauses: list[str] = []
    params: list[Any] = []

    clean_search = search.strip()
    if clean_search:
        where_clauses.append("(p.name LIKE %s OR p.sku LIKE %s)")
        like_term = f"%{clean_search}%"
        params.extend([like_term, like_term])

    if category_id is not None:
        where_clauses.append("p.category_id = %s")
        params.append(category_id)

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

    sort_map = {
        "id": "p.id",
        "sku": "p.sku",
        "name": "p.name",
        "category": "c.name",
        "quantity": "p.quantity",
        "unit_price": "p.unit_price",
        "last_updated": "p.last_updated",
    }
    order_col = sort_map.get(sort_by, "p.name")
    order_dir = "ASC" if sort_asc else "DESC"

    rows = fetch_all(
        f"""
        SELECT p.id, p.sku, p.name, p.category_id, c.name AS category_name,
               p.description, p.quantity, p.unit_of_measurement, p.reorder_level,
               p.warehouse_location, p.unit_price, p.last_updated, p.created_at
        FROM products p
        JOIN categories c ON c.id = p.category_id
        {where_sql}
        ORDER BY {order_col} {order_dir}
        """,
        params,
    )

    enriched: list[dict[str, Any]] = []
    status_filter = stock_status.upper().strip()
    for row in rows:
        status = compute_stock_status(row["quantity"], row["reorder_level"], settings)
        if status_filter != "ALL" and status != status_filter:
            continue
        row["stock_status"] = status
        row["unit_price"] = float(row["unit_price"])
        row["stock_value"] = round(row["quantity"] * row["unit_price"], 2)
        enriched.append(row)
    return enriched


def get_product_by_id(product_id: int) -> dict[str, Any] | None:
    """Return full details for a single product."""
    row = fetch_one(
        """
        SELECT p.*, c.name AS category_name
        FROM products p
        JOIN categories c ON c.id = p.category_id
        WHERE p.id = %s
        """,
        (product_id,),
    )
    if not row:
        return None
    row["stock_status"] = compute_stock_status(row["quantity"], row["reorder_level"])
    row["unit_price"] = float(row["unit_price"])
    row["stock_value"] = round(row["quantity"] * row["unit_price"], 2)
    return row


def create_product(
    sku: str,
    name: str,
    category_id: int,
    description: str,
    quantity: int,
    unit_of_measurement: str,
    reorder_level: int,
    warehouse_location: str,
    unit_price: float,
    created_by_user_id: int | None = None,
) -> int:
    """Validate and insert a new product with unique SKU and non-negative quantities."""
    clean_sku = sanitize_code(sku)
    clean_name = name.strip()
    clean_uom = unit_of_measurement.strip() or "pcs"
    clean_loc = warehouse_location.strip()

    if not clean_sku:
        raise ValidationError("SKU is required (letters, numbers, '-' or '_').")
    if not clean_name:
        raise ValidationError("Product name is required.")
    if not clean_loc:
        raise ValidationError("Warehouse location is required.")
    if quantity < 0:
        raise ValidationError("Available quantity cannot be negative.")
    if reorder_level < 0:
        raise ValidationError("Reorder level cannot be negative.")
    if unit_price < 0:
        raise ValidationError("Unit price cannot be negative.")

    existing = fetch_one("SELECT id FROM products WHERE UPPER(sku) = UPPER(%s)", (clean_sku,))
    if existing:
        raise ValidationError(f"Duplicate SKU '{clean_sku}' is not allowed. Each product must have a unique SKU.")

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(
                """
                INSERT INTO products (
                    sku, name, category_id, description, quantity,
                    unit_of_measurement, reorder_level, warehouse_location, unit_price
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    clean_sku,
                    clean_name,
                    category_id,
                    description.strip() or None,
                    int(quantity),
                    clean_uom,
                    int(reorder_level),
                    clean_loc,
                    round(float(unit_price), 2),
                ),
            )
            product_id = cursor.lastrowid
            if quantity > 0 and created_by_user_id is not None:
                cursor.execute(
                    """
                    INSERT INTO stock_transactions (
                        product_id, transaction_type, quantity, previous_quantity,
                        new_quantity, performed_by_user_id, notes
                    )
                    VALUES (%s, 'IN', %s, 0, %s, %s, %s)
                    """,
                    (product_id, int(quantity), int(quantity), created_by_user_id, "Initial stock on product creation"),
                )
            conn.commit()
            return product_id
        except IntegrityError as exc:
            conn.rollback()
            raise ValidationError(
                f"Unable to save product. Ensure SKU '{clean_sku}' is unique and category exists."
            ) from exc
        finally:
            cursor.close()


def update_product(
    product_id: int,
    sku: str,
    name: str,
    category_id: int,
    description: str,
    quantity: int,
    unit_of_measurement: str,
    reorder_level: int,
    warehouse_location: str,
    unit_price: float,
) -> None:
    """Validate and update an existing product."""
    clean_sku = sanitize_code(sku)
    clean_name = name.strip()
    clean_uom = unit_of_measurement.strip() or "pcs"
    clean_loc = warehouse_location.strip()

    if not clean_sku:
        raise ValidationError("SKU is required.")
    if not clean_name:
        raise ValidationError("Product name is required.")
    if not clean_loc:
        raise ValidationError("Warehouse location is required.")
    if quantity < 0:
        raise ValidationError("Available quantity cannot be negative.")
    if reorder_level < 0:
        raise ValidationError("Reorder level cannot be negative.")
    if unit_price < 0:
        raise ValidationError("Unit price cannot be negative.")

    duplicate = fetch_one(
        "SELECT id FROM products WHERE UPPER(sku) = UPPER(%s) AND id <> %s",
        (clean_sku, product_id),
    )
    if duplicate:
        raise ValidationError(f"Another product already uses SKU '{clean_sku}'.")

    execute_write(
        """
        UPDATE products
        SET sku = %s,
            name = %s,
            category_id = %s,
            description = %s,
            quantity = %s,
            unit_of_measurement = %s,
            reorder_level = %s,
            warehouse_location = %s,
            unit_price = %s
        WHERE id = %s
        """,
        (
            clean_sku,
            clean_name,
            category_id,
            description.strip() or None,
            int(quantity),
            clean_uom,
            int(reorder_level),
            clean_loc,
            round(float(unit_price), 2),
            product_id,
        ),
    )


def delete_product(product_id: int) -> None:
    """Delete a product if it has no dependent orders or stock transaction history."""
    order_ref = fetch_one("SELECT COUNT(*) AS cnt FROM orders WHERE product_id = %s", (product_id,))
    tx_ref = fetch_one("SELECT COUNT(*) AS cnt FROM stock_transactions WHERE product_id = %s", (product_id,))
    if (order_ref and order_ref["cnt"] > 0) or (tx_ref and tx_ref["cnt"] > 0):
        raise ValidationError(
            "This product has linked order or stock transaction history and cannot be permanently deleted. "
            "Adjust its quantity to 0 instead to preserve audit integrity."
        )
    execute_write("DELETE FROM products WHERE id = %s", (product_id,))
