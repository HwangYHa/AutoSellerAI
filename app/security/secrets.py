"""Secret resolution helpers.

Supports Docker/Kubernetes-style *_FILE indirection so credentials do not need
to be embedded in .env or compose files. Direct environment variables still
work for local compatibility.
"""
from __future__ import annotations

import os
from pathlib import Path


SECRET_ENV_NAMES = (
    "SECRET_KEY",
    "SELLER_API_TOKEN",
    "POSTGRES_PASSWORD",
    "AUTOSELLER_DATA_ENCRYPTION_KEY",
    "NAVER_CLIENT_SECRET",
    "NAVER_SEARCH_CLIENT_SECRET",
    "NAVER_API_HUB_CLIENT_SECRET",
    "NAVER_AD_API_KEY",
    "NAVER_AD_SECRET_KEY",
    "NAVER_LOGIN_PW",
    "COUPANG_ACCESS_KEY",
    "COUPANG_SECRET_KEY",
    "DOMEGGOOK_API_KEY",
    "DOMEGGOOK_PASSWORD",
    "DOMEMAI_API_KEY",
    "ONCHANNEL_LOGIN_PW",
    "OWNERCLAN_PASSWORD",
    "CLAUDE_API_KEY",
    "OPENAI_API_KEY",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "THREADS_APP_SECRET",
    "THREADS_ACCESS_TOKEN",
    "THREADS_TOKEN_ENCRYPTION_KEY",
    "TELEGRAM_BOT_TOKEN",
    "SENTRY_DSN",
)


def resolve_secret(name: str, default: str = "") -> str:
    direct = os.getenv(name)
    if direct not in (None, ""):
        return str(direct)

    file_name = os.getenv(f"{name}_FILE", "").strip()
    if not file_name:
        return default

    path = Path(file_name)
    if not path.is_file():
        raise FileNotFoundError(f"Secret file not found for {name}: {path}")
    return path.read_text(encoding="utf-8").strip()


def hydrate_secret_environment() -> dict[str, str]:
    """Populate missing direct env vars from *_FILE references once at startup."""
    hydrated: dict[str, str] = {}
    for name in SECRET_ENV_NAMES:
        if os.getenv(name) not in (None, ""):
            continue
        file_name = os.getenv(f"{name}_FILE", "").strip()
        if not file_name:
            continue
        value = resolve_secret(name)
        os.environ[name] = value
        hydrated[name] = file_name
    return hydrated
