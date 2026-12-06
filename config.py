"""Application and MySQL configuration loader supporting st.secrets, env vars, and .env."""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from dotenv import dotenv_values

BASE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class MySQLConfig:
    """Connection parameters for local or remote/cloud MySQL databases."""

    host: str
    port: int
    user: str
    password: str
    database: str
    pool_size: int = 10
    connection_timeout: int = 10
    ssl_mode: str = ""
    ssl_ca_path: str = ""

    def connect_kwargs(self, include_database: bool = True) -> dict:
        """Build keyword arguments for mysql.connector.connect / pooling."""
        kwargs: dict = {
            "host": self.host,
            "port": self.port,
            "user": self.user,
            "password": self.password,
            "connection_timeout": self.connection_timeout,
        }
        if include_database and self.database:
            kwargs["database"] = self.database

        mode = self.ssl_mode.upper().strip()
        ca_path = self.ssl_ca_path
        if not ca_path and mode in {"VERIFY_CA", "VERIFY_IDENTITY"}:
            try:
                import certifi

                ca_path = certifi.where()
            except Exception:
                ca_path = ""

        if mode == "DISABLED":
            kwargs["ssl_disabled"] = True
        elif mode in {"REQUIRED", "PREFERRED"}:
            kwargs["ssl_disabled"] = False
            if ca_path:
                kwargs["ssl_ca"] = ca_path
        elif mode == "VERIFY_CA":
            kwargs["ssl_disabled"] = False
            kwargs["ssl_verify_cert"] = True
            if ca_path:
                kwargs["ssl_ca"] = ca_path
        elif mode == "VERIFY_IDENTITY":
            kwargs["ssl_disabled"] = False
            kwargs["ssl_verify_cert"] = True
            kwargs["ssl_verify_identity"] = True
            if ca_path:
                kwargs["ssl_ca"] = ca_path
        elif ca_path:
            kwargs["ssl_disabled"] = False
            kwargs["ssl_verify_cert"] = True
            kwargs["ssl_ca"] = ca_path

        return kwargs


@dataclass(frozen=True)
class AppConfig:
    """Deployment environment and bootstrap security configuration."""

    env: str
    session_timeout_minutes: int
    show_demo_credentials: bool
    seed_demo_data: bool
    initial_manager_username: str
    initial_manager_password: str
    initial_manager_name: str
    initial_manager_email: str

    @property
    def is_production(self) -> bool:
        return self.env == "production"


def _read_dotenv() -> dict[str, str]:
    """Read key/value pairs from local .env file if present (without mutating os.environ)."""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return {}
    raw = dotenv_values(env_file)
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def _read_streamlit_secrets(section: str) -> dict:
    """Safely read a section from Streamlit secrets when running inside Streamlit."""
    try:
        import streamlit as st

        if section in st.secrets:
            return dict(st.secrets[section])
    except Exception:
        return {}
    return {}


def _resolve_value(
    secret_dict: dict,
    secret_key: str,
    env_keys: tuple[str, ...],
    dotenv_map: dict[str, str],
    default: str = "",
) -> str:
    """Resolve config value in priority order: os.environ -> st.secrets -> .env -> default."""
    for ek in env_keys:
        if ek in os.environ and os.environ[ek] != "":
            return str(os.environ[ek]).strip()
    if secret_key in secret_dict and secret_dict[secret_key] is not None:
        return str(secret_dict[secret_key]).strip()
    for ek in env_keys:
        if ek in dotenv_map and dotenv_map[ek] != "":
            return str(dotenv_map[ek]).strip()
    return default


def _resolve_ca_path(ca_value: str) -> str:
    """Accept either a file path or inline PEM certificate content from secrets/env."""
    cleaned = ca_value.strip()
    if not cleaned:
        return ""
    if "-----BEGIN" in cleaned:
        pem_text = cleaned.replace("\\n", "\n")
        digest = hashlib.sha256(pem_text.encode("utf-8")).hexdigest()[:12]
        cert_path = Path(tempfile.gettempdir()) / f"wims_mysql_ca_{digest}.pem"
        if not cert_path.exists():
            cert_path.write_text(pem_text + "\n", encoding="utf-8")
            try:
                os.chmod(cert_path, 0o600)
            except OSError:
                pass
        return str(cert_path)
    return cleaned


def _parse_mysql_url(url_value: str) -> dict[str, str]:
    """Parse mysql://user:pass@host:port/database?ssl-mode=... connection strings."""
    parsed = urlparse(url_value)
    if not parsed.hostname:
        return {}
    qs = parse_qs(parsed.query)
    ssl_mode = ""
    for key in ("ssl-mode", "ssl_mode", "sslmode"):
        if key in qs and qs[key]:
            ssl_mode = qs[key][0]
            break
    db_name = parsed.path.lstrip("/") if parsed.path else ""
    return {
        "host": parsed.hostname or "",
        "port": str(parsed.port or 3306),
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "database": unquote(db_name),
        "ssl_mode": ssl_mode,
    }


def _parse_bool(val: str, default: bool) -> bool:
    if not val:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def get_mysql_config() -> MySQLConfig:
    """Resolve MySQL parameters from os.environ, st.secrets, or .env."""
    dotenv_map = _read_dotenv()
    secrets_mysql = _read_streamlit_secrets("mysql")

    env_url = _resolve_value({}, "url", ("MYSQL_URL", "DATABASE_URL"), {}, "")
    secret_url = _resolve_value(secrets_mysql, "url", (), {}, "")
    dotenv_url = _resolve_value({}, "url", ("MYSQL_URL", "DATABASE_URL"), dotenv_map, "")

    env_url_parts = _parse_mysql_url(env_url) if env_url else {}
    secret_url_parts = _parse_mysql_url(secret_url) if secret_url else {}
    dotenv_url_parts = _parse_mysql_url(dotenv_url) if dotenv_url else {}

    def pick(secret_key: str, env_key: str, url_key: str, default: str) -> str:
        from_env = _resolve_value({}, secret_key, (env_key,), {}, "")
        if from_env != "":
            return from_env
        if env_url_parts.get(url_key, "") != "":
            return env_url_parts[url_key]
        from_secret = _resolve_value(secrets_mysql, secret_key, (), {}, "")
        if from_secret != "":
            return from_secret
        if secret_url_parts.get(url_key, "") != "":
            return secret_url_parts[url_key]
        from_dotenv = _resolve_value({}, secret_key, (env_key,), dotenv_map, "")
        if from_dotenv != "":
            return from_dotenv
        if dotenv_url_parts.get(url_key, "") != "":
            return dotenv_url_parts[url_key]
        return default

    host = pick("host", "MYSQL_HOST", "host", "127.0.0.1")
    port_raw = pick("port", "MYSQL_PORT", "port", "3306")
    user = pick("user", "MYSQL_USER", "user", "root")
    password = pick("password", "MYSQL_PASSWORD", "password", "")
    database = pick("database", "MYSQL_DATABASE", "database", "warehouse_ims")
    ssl_mode = pick("ssl_mode", "MYSQL_SSL_MODE", "ssl_mode", "")
    ssl_ca_raw = _resolve_value(
        secrets_mysql, "ssl_ca", ("MYSQL_SSL_CA",), dotenv_map, ""
    )
    pool_raw = _resolve_value(
        secrets_mysql, "pool_size", ("MYSQL_POOL_SIZE",), dotenv_map, "10"
    )
    timeout_raw = _resolve_value(
        secrets_mysql, "connection_timeout", ("MYSQL_CONNECT_TIMEOUT",), dotenv_map, "10"
    )

    try:
        pool_size = min(32, max(2, int(pool_raw)))
    except ValueError:
        pool_size = 10
    try:
        conn_timeout = max(3, int(timeout_raw))
    except ValueError:
        conn_timeout = 10

    return MySQLConfig(
        host=host,
        port=int(port_raw),
        user=user,
        password=password,
        database=database,
        pool_size=pool_size,
        connection_timeout=conn_timeout,
        ssl_mode=ssl_mode,
        ssl_ca_path=_resolve_ca_path(ssl_ca_raw),
    )


def get_app_config() -> AppConfig:
    """Resolve runtime deployment settings from os.environ, st.secrets, or .env."""
    dotenv_map = _read_dotenv()
    secrets_app = _read_streamlit_secrets("app")

    env_explicit = _resolve_value(secrets_app, "env", ("APP_ENV",), {}, "")
    env = (env_explicit or _resolve_value({}, "env", ("APP_ENV",), dotenv_map, "production")).lower()
    if env not in {"development", "production"}:
        env = "production"

    timeout_raw = _resolve_value(
        secrets_app, "session_timeout_minutes", ("APP_SESSION_TIMEOUT_MINUTES",), dotenv_map, "30"
    )
    try:
        session_timeout = max(5, int(timeout_raw))
    except ValueError:
        session_timeout = 30

    demo_dotenv = {} if env_explicit else dotenv_map
    default_demo = env == "development"
    show_demo = _parse_bool(
        _resolve_value(secrets_app, "show_demo_credentials", ("SHOW_DEMO_CREDENTIALS",), demo_dotenv, ""),
        default_demo,
    )
    seed_demo = _parse_bool(
        _resolve_value(secrets_app, "seed_demo_data", ("SEED_DEMO_DATA",), demo_dotenv, ""),
        default_demo,
    )

    return AppConfig(
        env=env,
        session_timeout_minutes=session_timeout,
        show_demo_credentials=show_demo,
        seed_demo_data=seed_demo,
        initial_manager_username=_resolve_value(
            secrets_app, "initial_manager_username", ("INITIAL_MANAGER_USERNAME",), dotenv_map, "manager"
        ),
        initial_manager_password=_resolve_value(
            secrets_app, "initial_manager_password", ("INITIAL_MANAGER_PASSWORD",), dotenv_map, "Manager@123"
        ),
        initial_manager_name=_resolve_value(
            secrets_app,
            "initial_manager_name",
            ("INITIAL_MANAGER_NAME",),
            dotenv_map,
            "Jenil Bahiram (Warehouse Manager)",
        ),
        initial_manager_email=_resolve_value(
            secrets_app,
            "initial_manager_email",
            ("INITIAL_MANAGER_EMAIL",),
            dotenv_map,
            "manager@warehouse-ims.local",
        ),
    )


def get_session_timeout_minutes() -> int:
    """Return inactivity timeout in minutes for online user tracking."""
    return get_app_config().session_timeout_minutes
