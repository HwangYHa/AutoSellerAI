"""Production readiness gate for AutoSellerAI Commerce OS.

This module is read-only. It checks whether the runtime is safe to promote to a
production environment without calling paid AI APIs or mutating marketplaces.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.db import get_db
from app.observability import observability_status
from app.os.control_center_read_model import integration_board
from app.os.pii_protection import pii_protection_status
from app.os.runtime_health import get_runtime_health
from app.os.models import OSProduct
from app.os.saas_models import OSUser


def _truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _check(
    rows: list[dict[str, Any]],
    *,
    key: str,
    label: str,
    status: str,
    blocking: bool,
    detail: str,
    remediation: str = "",
) -> None:
    rows.append(
        {
            "key": key,
            "label": label,
            "status": status,
            "blocking": bool(blocking),
            "detail": detail,
            "remediation": remediation,
        }
    )


def _dropship_product_count(tenant_id: int) -> int:
    with get_db() as db:
        query = db.query(OSProduct).filter(
            OSProduct.tenant_id == int(tenant_id),
            OSProduct.fulfillment_mode == "dropship",
        )
        counter = getattr(query, "count", None)
        if callable(counter):
            return int(counter())
        # Keeps lightweight test doubles/backward-compatible query wrappers usable.
        return len(query.all())


def get_production_readiness(
    tenant_id: int = 1,
    *,
    strict: bool | None = None,
) -> dict[str, Any]:
    """Return a production-readiness report.

    strict=True means production promotion rules are enforced even when ENV is
    currently local/dev/test. The report never performs external side effects.
    """
    settings = get_settings()
    env = str(settings.env or "local").strip().lower()
    strict_mode = bool(strict) if strict is not None else env == "production"
    deployment_mode = str(os.getenv("AUTOSELLER_DEPLOYMENT_MODE", "local_dev") or "").strip().lower()
    bind_host = str(os.getenv("AUTOSELLER_BIND_HOST", "127.0.0.1") or "").strip().lower()
    personal_local = deployment_mode == "personal_local"
    loopback_only = bind_host in {"127.0.0.1", "localhost", "::1"}

    runtime = get_runtime_health()
    integrations = integration_board(int(tenant_id))
    obs = observability_status("autoseller-api")
    pii = pii_protection_status()
    dropship_products = _dropship_product_count(int(tenant_id))

    with get_db() as db:
        owners = db.query(OSUser).filter(
            OSUser.tenant_id == int(tenant_id),
            OSUser.role == "owner",
            OSUser.status == "active",
        ).all()
        owner_with_password = sum(1 for row in owners if bool(str(row.password_hash or "").strip()))

    rows: list[dict[str, Any]] = []

    local_surface_ok = (not personal_local) or loopback_only
    _check(
        rows,
        key="personal_local_bind",
        label="Personal deployment loopback isolation",
        status="pass" if local_surface_ok else "fail",
        blocking=personal_local and not local_surface_ok,
        detail=f"mode={deployment_mode}, bind_host={bind_host}",
        remediation=(
            "개인 Production 모드에서는 AUTOSELLER_BIND_HOST=127.0.0.1로 유지하고 "
            "Docker published ports를 loopback에만 바인딩하세요."
        ),
    )

    env_ok = env == "production"
    _check(
        rows,
        key="environment",
        label="Production environment mode",
        status="pass" if env_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not env_ok,
        detail=f"ENV={env}",
        remediation="Production 배포에서는 ENV=production으로 설정하세요.",
    )

    database = runtime.get("database") or {}
    db_ok = database.get("status") == "ok" and database.get("dialect") == "postgresql"
    _check(
        rows,
        key="postgresql",
        label="PostgreSQL source of truth",
        status="pass" if db_ok else "fail",
        blocking=not db_ok,
        detail=(
            f"dialect={database.get('dialect', 'unknown')}, "
            f"status={database.get('status', 'unknown')}"
        ),
        remediation="Production은 PostgreSQL DATABASE_URL을 사용하고 DB 연결을 정상화하세요.",
    )

    runtime_ready = bool(runtime.get("ready"))
    _check(
        rows,
        key="runtime",
        label="Runtime readiness",
        status="pass" if runtime_ready else "fail",
        blocking=not runtime_ready,
        detail=(
            f"status={runtime.get('status', 'unknown')}, "
            f"workers={(runtime.get('rq') or {}).get('worker_count', 0)}"
        ),
        remediation="DB/Redis/RQ worker/critical configuration health를 복구하세요.",
    )

    owner_ok = owner_with_password >= 1
    _check(
        rows,
        key="owner_account",
        label="Authenticated owner account",
        status="pass" if owner_ok else "fail",
        blocking=not owner_ok,
        detail=f"active owners={len(owners)}, password-enabled owners={owner_with_password}",
        remediation="최소 1명의 active owner 계정을 비밀번호와 함께 생성하세요.",
    )

    control_token = str(os.getenv("SELLER_API_TOKEN", "") or "").strip()
    token_ok = len(control_token) >= 32
    _check(
        rows,
        key="control_token",
        label="Seller API control token",
        status="pass" if token_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not token_ok,
        detail="configured" if control_token else "missing",
        remediation="32자 이상의 무작위 SELLER_API_TOKEN을 안전한 secret으로 주입하세요.",
    )

    secret_key = str(settings.secret_key or "").strip()
    secret_ok = len(secret_key) >= 32
    _check(
        rows,
        key="secret_key",
        label="Application secret key",
        status="pass" if secret_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not secret_ok,
        detail="configured" if secret_key else "missing",
        remediation="32자 이상의 무작위 SECRET_KEY를 Secret Manager에서 주입하세요.",
    )

    pii_key_ok = bool(pii.get("key_configured"))
    _check(
        rows,
        key="pii_encryption_key",
        label="PII data encryption key",
        status="pass" if pii_key_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not pii_key_ok,
        detail="configured" if pii_key_ok else "missing",
        remediation=(
            "scripts/generate_data_key.py로 256-bit 키를 생성하고 "
            "AUTOSELLER_DATA_ENCRYPTION_KEY 또는 AUTOSELLER_DATA_ENCRYPTION_KEY_FILE로 주입하세요."
        ),
    )

    plaintext_pii = int(pii.get("plaintext_values") or 0)
    pii_data_ok = plaintext_pii == 0
    _check(
        rows,
        key="pii_plaintext_migration",
        label="Canonical order PII encrypted at rest",
        status="pass" if pii_data_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not pii_data_ok,
        detail=(
            f"plaintext={plaintext_pii}, "
            f"encrypted={int(pii.get('encrypted_values') or 0)}, "
            f"rows={int(pii.get('rows') or 0)}"
        ),
        remediation=(
            "alembic upgrade head 후 scripts/encrypt_order_pii.py --dry-run, "
            "실행, --verify 순서로 기존 주문 PII를 암호화하세요."
        ),
    )

    cookie_secure = _truthy(os.getenv("AUTOSELLER_COOKIE_SECURE", "false"))
    cookie_ok = cookie_secure or (personal_local and loopback_only)
    _check(
        rows,
        key="secure_cookie",
        label="Browser session transport protection",
        status="pass" if cookie_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not cookie_ok,
        detail=(
            f"AUTOSELLER_COOKIE_SECURE={str(cookie_secure).lower()}, "
            f"mode={deployment_mode}, loopback_only={str(loopback_only).lower()}"
        ),
        remediation=(
            "외부/원격 HTTPS 배포는 AUTOSELLER_COOKIE_SECURE=true가 필요합니다. "
            "개인 PC HTTP 운영은 personal_local + 127.0.0.1 바인딩일 때만 예외 허용됩니다."
        ),
    )

    debug_ok = not bool(settings.debug)
    _check(
        rows,
        key="debug_disabled",
        label="Debug mode disabled",
        status="pass" if debug_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not debug_ok,
        detail=f"DEBUG={str(settings.debug).lower()}",
        remediation="Production에서는 DEBUG=false를 사용하세요.",
    )

    postgres_password = str(os.getenv("POSTGRES_PASSWORD", "") or "").strip()
    db_password_ok = bool(postgres_password) and postgres_password != "autoseller_local"
    _check(
        rows,
        key="postgres_password",
        label="Non-default PostgreSQL password",
        status="pass" if db_password_ok else ("fail" if strict_mode else "warn"),
        blocking=strict_mode and not db_password_ok,
        detail="custom password configured" if db_password_ok else "default/empty password",
        remediation="POSTGRES_PASSWORD에 강력한 비밀번호를 Secret Manager로 주입하세요.",
    )

    market_total = int(integrations["metrics"].get("marketplaces", 0))
    market_ready = int(integrations["metrics"].get("marketplaces_configured", 0))
    market_ok = market_ready >= 1
    _check(
        rows,
        key="marketplace_integration",
        label="Marketplace integration",
        status="pass" if market_ok else "fail",
        blocking=not market_ok,
        detail=f"configured={market_ready}/{market_total}",
        remediation="쿠팡 또는 스마트스토어 중 최소 1개 판매채널 자격증명을 설정하세요.",
    )

    supplier_total = int(integrations["metrics"].get("suppliers", 0))
    supplier_ready = int(integrations["metrics"].get("suppliers_configured", 0))
    supplier_required = dropship_products > 0
    supplier_ok = (supplier_ready >= 1) or not supplier_required
    _check(
        rows,
        key="supplier_integration",
        label="Supplier integration",
        status="pass" if supplier_ok else "fail",
        blocking=not supplier_ok,
        detail=(
            f"configured={supplier_ready}/{supplier_total}, "
            f"dropship_products={dropship_products}, required={str(supplier_required).lower()}"
        ),
        remediation=(
            "위탁판매 상품이 있으므로 오너클랜/온채널/도매꾹·도매매 등 "
            "최소 1개 공급처 연결을 설정하세요."
        ),
    )

    monitoring_ok = bool(obs.get("sentry_enabled") or obs.get("otel_enabled"))
    _check(
        rows,
        key="external_observability",
        label="External error/trace monitoring",
        status="pass" if monitoring_ok else "warn",
        blocking=False,
        detail=(
            f"sentry={obs.get('sentry_enabled', False)}, "
            f"otel={obs.get('otel_enabled', False)}"
        ),
        remediation="Production에서는 Sentry 또는 OTLP Collector 연결을 권장합니다.",
    )

    backup_tool = Path("scripts/postgres_backup.py")
    backup_ok = backup_tool.exists()
    _check(
        rows,
        key="backup_tooling",
        label="Backup and restore tooling",
        status="pass" if backup_ok else "fail",
        blocking=not backup_ok,
        detail=str(backup_tool),
        remediation="PostgreSQL backup/restore drill 도구를 배포 아티팩트에 포함하세요.",
    )

    safe_defaults = not bool(settings.fulfillment_auto_purchase_enabled)
    _check(
        rows,
        key="dangerous_automation_default",
        label="Dangerous automation safe default",
        status="pass" if safe_defaults else "warn",
        blocking=False,
        detail=f"FULFILLMENT_AUTO_PURCHASE_ENABLED={str(settings.fulfillment_auto_purchase_enabled).lower()}",
        remediation="자동 실결제를 사용할 경우 승인 정책과 한도를 다시 검토하세요.",
    )

    blockers = [row for row in rows if row["blocking"] and row["status"] == "fail"]
    warnings = [row for row in rows if row["status"] == "warn"]
    passed = [row for row in rows if row["status"] == "pass"]

    return {
        "tenant_id": int(tenant_id),
        "strict": strict_mode,
        "environment": env,
        "deployment_mode": deployment_mode,
        "bind_host": bind_host,
        "ready_for_production": len(blockers) == 0,
        "summary": {
            "total": len(rows),
            "passed": len(passed),
            "warnings": len(warnings),
            "blockers": len(blockers),
        },
        "checks": rows,
        "blocker_keys": [row["key"] for row in blockers],
    }
