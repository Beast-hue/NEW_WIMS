"""MySQL connection management, pooling, SSL support, and schema initialization helpers."""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import mysql.connector
from mysql.connector import Error as MySQLError
from mysql.connector.pooling import MySQLConnectionPool

from config import MySQLConfig, get_mysql_config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_POOL_LOCK = threading.Lock()
_POOL: MySQLConnectionPool | None = None
_POOL_KEY: tuple[str, int, str, str, str, str] | None = None


class DatabaseError(RuntimeError):
    """Domain-friendly database error wrapping MySQL driver failures."""


def _pool_signature(cfg: MySQLConfig) -> tuple[str, int, str, str, str, str]:
    return (cfg.host, cfg.port, cfg.user, cfg.database, cfg.ssl_mode, cfg.ssl_ca_path)


def _ensure_database_exists(cfg: MySQLConfig) -> None:
    """Attempt to create the target database when connecting to a fresh MySQL instance."""
    conn = mysql.connector.connect(**cfg.connect_kwargs(include_database=False))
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


def _create_pool(cfg: MySQLConfig) -> MySQLConnectionPool:
    return MySQLConnectionPool(
        pool_name="wims_pool",
        pool_size=cfg.pool_size,
        pool_reset_session=True,
        autocommit=False,
        **cfg.connect_kwargs(include_database=True),
    )


def get_pool() -> MySQLConnectionPool:
    """Return (or lazily create) a thread-safe pooled MySQL connection manager."""
    global _POOL, _POOL_KEY
    cfg = get_mysql_config()
    key = _pool_signature(cfg)
    with _POOL_LOCK:
        if _POOL is None or _POOL_KEY != key:
            try:
                _POOL = _create_pool(cfg)
            except MySQLError as exc:
                # Error 1049 = Unknown database; try creating it (falls back cleanly if managed DB denies CREATE)
                if getattr(exc, "errno", None) == 1049:
                    _ensure_database_exists(cfg)
                    _POOL = _create_pool(cfg)
                else:
                    raise
            _POOL_KEY = key
        return _POOL


def reset_pool() -> None:
    """Clear the cached pool (useful after configuration changes or tests)."""
    global _POOL, _POOL_KEY
    with _POOL_LOCK:
        _POOL = None
        _POOL_KEY = None


@contextmanager
def get_connection() -> Iterator[Any]:
    """Yield a healthy pooled MySQL connection with automatic reconnect & rollback on failure."""
    try:
        conn = get_pool().get_connection()
        if not conn.is_connected():
            conn.ping(reconnect=True, attempts=2, delay=1)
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
    """Ensure the target database is reachable and all schema tables exist."""
    cfg = get_mysql_config()
    try:
        conn_test = mysql.connector.connect(**cfg.connect_kwargs(include_database=True))
        conn_test.close()
    except MySQLError as exc:
        if getattr(exc, "errno", None) == 1049:
            _ensure_database_exists(cfg)
        else:
            raise DatabaseError(f"Unable to connect to MySQL: {exc}") from exc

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
    """Verify MySQL connectivity and schema availability."""
    try:
        row = fetch_one("SELECT VERSION() AS version, DATABASE() AS db_name")
        if not row:
            return False, "Connected, but version query returned no data."
        tbl = fetch_one(
            """
            SELECT COUNT(*) AS tbl_count
            FROM information_schema.tables
            WHERE table_schema = DATABASE()
              AND table_name IN ('users', 'products', 'categories', 'orders', 'stock_transactions', 'reports')
            """
        )
        if not tbl or int(tbl["tbl_count"]) < 6:
            return False, f"Connected to MySQL {row['version']} ({row['db_name']}), schema initialization required."
        return True, f"Connected to MySQL {row['version']} ({row['db_name']})"
    except Exception as exc:
        return False, str(exc)
