"""Configuration: env-loaded defaults overlaid by DB-stored settings.

Env values come from .env (or process env). The settings page lets the user
override a small subset at runtime without restarting; those overrides live in
the `settings` table and take precedence at read time.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")


def _env(key: str, default: str = "") -> str:
    val = os.getenv(key)
    return val if val is not None else default


def _bool(val: str | None) -> bool:
    return str(val or "").strip().lower() in {"1", "true", "yes", "on"}


# Keys the settings page is allowed to override.
OVERRIDABLE_KEYS = (
    "DEFAULT_POSTAL_CODE",
    "DEFAULT_RETAILER_KEY",
    "TZ",
    "NOTIFICATION_METHOD",
    "NTFY_SERVER",
    "NTFY_TOPIC",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASS",
    "SMTP_FROM",
    "SMTP_TO",
    "SMTP_USE_TLS",
)


@dataclass(frozen=True)
class EnvConfig:
    instacart_api_key: str
    instacart_env: str
    database_url: str
    app_host: str
    app_port: int
    log_level: str
    basic_auth_user: str
    basic_auth_pass: str

    @property
    def instacart_base_url(self) -> str:
        if self.instacart_env.lower() == "prod":
            return "https://connect.instacart.com"
        return "https://connect.dev.instacart.tools"


def env_config() -> EnvConfig:
    return EnvConfig(
        instacart_api_key=_env("INSTACART_API_KEY"),
        instacart_env=_env("INSTACART_ENV", "dev"),
        database_url=_env("DATABASE_URL", "sqlite:///./data/app.db"),
        app_host=_env("APP_HOST", "0.0.0.0"),
        app_port=int(_env("APP_PORT", "8080")),
        log_level=_env("LOG_LEVEL", "INFO"),
        basic_auth_user=_env("BASIC_AUTH_USER"),
        basic_auth_pass=_env("BASIC_AUTH_PASS"),
    )


def setup_logging() -> None:
    level = getattr(logging, env_config().log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def get_setting(key: str, default: str = "") -> str:
    """Read a setting: DB override wins; falls back to env, then default."""
    from db import session_scope
    from models import Setting

    if key in OVERRIDABLE_KEYS:
        with session_scope() as s:
            row = s.get(Setting, key)
            if row is not None and row.value not in (None, ""):
                return row.value
    return _env(key, default)


def set_settings(values: dict[str, str]) -> None:
    from db import session_scope
    from models import Setting

    with session_scope() as s:
        for k, v in values.items():
            if k not in OVERRIDABLE_KEYS:
                continue
            row = s.get(Setting, k)
            if row is None:
                s.add(Setting(key=k, value=v))
            else:
                row.value = v


def settings_snapshot(keys: Iterable[str] = OVERRIDABLE_KEYS) -> dict[str, str]:
    return {k: get_setting(k) for k in keys}


def notification_method() -> str:
    return (get_setting("NOTIFICATION_METHOD", "ntfy") or "none").lower()


def app_timezone() -> str:
    return get_setting("TZ", "America/New_York") or "America/New_York"


def smtp_use_tls() -> bool:
    return _bool(get_setting("SMTP_USE_TLS", "true"))
