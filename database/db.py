"""MySQL connection management, pooling, and schema initialization helpers."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import mysql.connector
from mysql.connector import Error as MySQLError
from mysql.connector.pooling import MySQLConnectionPool

from config import get_mysql_config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_POOL: MySQLConnectionPool | None = None
_POOL_KEY: tuple[str, int, str, str] | None = None


class DatabaseError(RuntimeError):
    """Domain-friendly database error wrapping MySQL driver failures."""


def _ensure_database_exists() -> None:
    """Create the target MySQL database if it does not yet exist."""
    cfg = get_mysql_config()
    conn = mysql.connector.connect(
        host=cfg.host,
        port=cfg.port,
        user=cfg.user,
        password=cfg.password,
        connection_timeout=8,
    )
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"CREATE DATABASE IF NOT EXISTS `{cfg.database}` "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
        )
        conn.commit()
        cursor.close()
    finally:
        conn.close()


def get_pool() -> MySQLConnectionPool:
    """Return (or lazily create) a pooled MySQL connection manager."""
    global _POOL, _POOL_KEY
    cfg = get_mysql_config()
    key = (cfg.host, cfg.port, cfg.user, cfg.database)
    if _POOL is None or _POOL_KEY != key:
        _ensure_database_exists()
        _POOL = MySQLConnectionPool(
            pool_name="wims_pool",
            pool_size=8,
            pool_reset_session=True,
            host=cfg.host,
            port=cfg.port,
            user=cfg.user,
            password=cfg.password,
            database=cfg.database,
            autocommit=False,
            connection_timeout=8,
        )
        _POOL_KEY = key
    return _POOL


def reset_pool() -> None:
    """Clear the cached pool (useful after configuration changes or tests)."""
    global _POOL, _POOL_KEY
    _POOL = None
    _POOL_KEY = None


@contextmanager
def get_connection() -> Iterator[Any]:
    """Yield a pooled MySQL connection with automatic rollback on failure."""
    try:
        conn = get_pool().get_connection()
    except MySQLError as exc:
        raise DatabaseError(f"Unable to connect to MySQL: {exc}") from exc

    try:
        yield conn
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
    finally:
        try:
            conn.close()
        except Exception:
            pass


def fetch_all(query: str, params: tuple | list | None = None) -> list[dict[str, Any]]:
    """Execute a SELECT query and return rows as dictionaries."""
    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(query, params or ())
            return list(cursor.fetchall())
        finally:
            cursor.close()


def fetch_one(query: str, params: tuple | list | None = None) -> dict[str, Any] | None:
    """Execute a SELECT query and return a single dictionary row or None."""
    with get_connection() as conn:
        cursor = conn.cursor(dictionary=True)
        try:
            cursor.execute(query, params or ())
            return cursor.fetchone()
        finally:
            cursor.close()


def execute_write(query: str, params: tuple | list | None = None) -> int:
    """Execute an INSERT/UPDATE/DELETE statement and commit, returning lastrowid or rowcount."""
    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.execute(query, params or ())
            conn.commit()
            return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
        finally:
            cursor.close()


def initialize_database() -> None:
    """Ensure the database exists and all schema tables are created."""
    _ensure_database_exists()
    sql_text = SCHEMA_PATH.read_text(encoding="utf-8")
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]

    with get_connection() as conn:
        cursor = conn.cursor()
        try:
            for stmt in statements:
                cursor.execute(stmt)
            conn.commit()
        finally:
            cursor.close()


def check_connection() -> tuple[bool, str]:
    """Verify MySQL connectivity and return (ok, status_message)."""
    try:
        row = fetch_one("SELECT VERSION() AS version, DATABASE() AS db_name")
        if row:
            return True, f"Connected to MySQL {row['version']} ({row['db_name']})"
        return False, "Connected, but version query returned no data."
    except Exception as exc:
        return False, str(exc)
