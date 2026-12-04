"""Application configuration loader supporting .env, env vars, and st.secrets."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class MySQLConfig:
    """Connection parameters for the MySQL database."""

    host: str
    port: int
    user: str
    password: str
    database: str


def _read_streamlit_secrets() -> dict:
    """Safely read [mysql] section from Streamlit secrets if available."""
    try:
        import streamlit as st

        if "mysql" in st.secrets:
            return dict(st.secrets["mysql"])
    except Exception:
        return {}
    return {}


def get_mysql_config() -> MySQLConfig:
    """Resolve MySQL configuration from st.secrets first, then .env / env vars."""
    load_dotenv(BASE_DIR / ".env", override=True)
    secrets_mysql = _read_streamlit_secrets()

    host = str(secrets_mysql.get("host") or os.getenv("MYSQL_HOST") or "127.0.0.1").strip()
    port_raw = secrets_mysql.get("port") or os.getenv("MYSQL_PORT") or "3306"
    user = str(secrets_mysql.get("user") or os.getenv("MYSQL_USER") or "root").strip()
    password = str(
        secrets_mysql.get("password")
        if "password" in secrets_mysql
        else os.getenv("MYSQL_PASSWORD", "")
    )
    database = str(
        secrets_mysql.get("database") or os.getenv("MYSQL_DATABASE") or "warehouse_ims"
    ).strip()

    return MySQLConfig(
        host=host,
        port=int(port_raw),
        user=user,
        password=password,
        database=database,
    )


def get_session_timeout_minutes() -> int:
    """Return inactivity timeout in minutes for online user tracking."""
    raw = os.getenv("APP_SESSION_TIMEOUT_MINUTES", "30")
    try:
        return max(5, int(raw))
    except ValueError:
        return 30
