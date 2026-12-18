from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.release_readiness import get_production_readiness
from app.os.saas_models import OSUser
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _owner():
    ensure_os_schema()
    email = f"release-{uuid4().hex}@example.com"
    with get_db() as db:
        row = OSUser(
            tenant_id=1,
            email=email,
            display_name="Release Owner",
            role="owner",
            status="active",
            password_hash="$2b$12$pytest.placeholder.hash",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id)


def _cleanup(user_id: int):
    with get_db() as db:
        row = db.get(OSUser, int(user_id))
        if row:
            db.delete(row)
            db.commit()


def _healthy_runtime():
    return {
        "ok": True,
        "ready": True,
        "status": "ok",
        "database": {"status": "ok", "dialect": "postgresql"},
        "rq": {"worker_count": 7},
    }


def _integrations():
    return {
        "metrics": {
            "marketplaces": 2,
            "marketplaces_configured": 1,
            "suppliers": 4,
            "suppliers_configured": 2,
        },
        "marketplaces": [],
        "suppliers": [],
    }


def test_strict_production_readiness_passes_when_critical_requirements_are_met(monkeypatch):
    user_id = _owner()
    try:
        monkeypatch.setattr("app.os.release_readiness.get_runtime_health", _healthy_runtime)
        monkeypatch.setattr("app.os.release_readiness.integration_board", lambda tenant_id: _integrations())
        monkeypatch.setattr("app.os.release_readiness._dropship_product_count", lambda tenant_id: 1)
        monkeypatch.setattr(
            "app.os.release_readiness.observability_status",
            lambda service_name: {"sentry_enabled": True, "otel_enabled": False},
        )
        monkeypatch.setattr(
            "app.os.release_readiness.pii_protection_status",
            lambda: {
                "key_configured": True,
                "rows": 1,
                "plaintext_values": 0,
                "encrypted_values": 5,
                "empty_values": 0,
            },
        )
        monkeypatch.setattr(
            "app.os.release_readiness.get_settings",
            lambda: SimpleNamespace(
                env="production",
                secret_key="s" * 48,
                debug=False,
                fulfillment_auto_purchase_enabled=False,
            ),
        )
        monkeypatch.setenv("SELLER_API_TOKEN", "t" * 48)
        monkeypatch.setenv("AUTOSELLER_COOKIE_SECURE", "true")
        monkeypatch.setenv("POSTGRES_PASSWORD", "strong-production-password")

        report = get_production_readiness(1, strict=True)
        assert report["ready_for_production"] is True
        assert report["summary"]["blockers"] == 0
        assert "postgresql" not in report["blocker_keys"]
    finally:
        _cleanup(user_id)


def test_strict_production_readiness_reports_security_and_runtime_blockers(monkeypatch):
    user_id = _owner()
    try:
        monkeypatch.setattr(
            "app.os.release_readiness.get_runtime_health",
            lambda: {
                "ok": False,
                "ready": False,
                "status": "down",
                "database": {"status": "ok", "dialect": "sqlite"},
                "rq": {"worker_count": 0},
            },
        )
        monkeypatch.setattr("app.os.release_readiness.integration_board", lambda tenant_id: {
            "metrics": {
                "marketplaces": 2,
                "marketplaces_configured": 0,
                "suppliers": 4,
                "suppliers_configured": 0,
            },
            "marketplaces": [],
            "suppliers": [],
        })
        monkeypatch.setattr("app.os.release_readiness._dropship_product_count", lambda tenant_id: 1)
        monkeypatch.setattr(
            "app.os.release_readiness.observability_status",
            lambda service_name: {"sentry_enabled": False, "otel_enabled": False},
        )
        monkeypatch.setattr(
            "app.os.release_readiness.pii_protection_status",
            lambda: {
                "key_configured": False,
                "rows": 1,
                "plaintext_values": 5,
                "encrypted_values": 0,
                "empty_values": 0,
            },
        )
        monkeypatch.setattr(
            "app.os.release_readiness.get_settings",
            lambda: SimpleNamespace(
                env="local",
                secret_key="",
                debug=True,
                fulfillment_auto_purchase_enabled=False,
            ),
        )
        monkeypatch.delenv("SELLER_API_TOKEN", raising=False)
        monkeypatch.setenv("AUTOSELLER_COOKIE_SECURE", "false")
        monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

        report = get_production_readiness(1, strict=True)
        assert report["ready_for_production"] is False
        keys = set(report["blocker_keys"])
        assert {
            "environment",
            "postgresql",
            "runtime",
            "control_token",
            "secret_key",
            "secure_cookie",
            "debug_disabled",
            "postgres_password",
            "marketplace_integration",
            "supplier_integration",
            "pii_encryption_key",
            "pii_plaintext_migration",
        } <= keys
    finally:
        _cleanup(user_id)


def test_strict_readiness_does_not_require_supplier_for_non_dropship_only(monkeypatch):
    user_id = _owner()
    try:
        monkeypatch.setattr("app.os.release_readiness.get_runtime_health", _healthy_runtime)
        no_supplier = _integrations()
        no_supplier["metrics"]["suppliers_configured"] = 0
        monkeypatch.setattr(
            "app.os.release_readiness.integration_board",
            lambda tenant_id: no_supplier,
        )
        monkeypatch.setattr("app.os.release_readiness._dropship_product_count", lambda tenant_id: 0)
        monkeypatch.setattr(
            "app.os.release_readiness.observability_status",
            lambda service_name: {"sentry_enabled": True, "otel_enabled": False},
        )
        monkeypatch.setattr(
            "app.os.release_readiness.pii_protection_status",
            lambda: {
                "key_configured": True,
                "rows": 0,
                "plaintext_values": 0,
                "encrypted_values": 0,
                "empty_values": 0,
            },
        )
        monkeypatch.setattr(
            "app.os.release_readiness.get_settings",
            lambda: SimpleNamespace(
                env="production",
                secret_key="s" * 48,
                debug=False,
                fulfillment_auto_purchase_enabled=False,
            ),
        )
        monkeypatch.setenv("SELLER_API_TOKEN", "t" * 48)
        monkeypatch.setenv("AUTOSELLER_COOKIE_SECURE", "true")
        monkeypatch.setenv("POSTGRES_PASSWORD", "strong-production-password")

        report = get_production_readiness(1, strict=True)
        supplier = next(row for row in report["checks"] if row["key"] == "supplier_integration")
        assert supplier["status"] == "pass"
        assert supplier["blocking"] is False
        assert "dropship_products=0" in supplier["detail"]
        assert report["ready_for_production"] is True
    finally:
        _cleanup(user_id)


def test_release_readiness_api_contract(monkeypatch):
    monkeypatch.setattr(
        "app.os.api_v4.get_production_readiness",
        lambda tenant_id, strict=False: {
            "tenant_id": tenant_id,
            "strict": strict,
            "environment": "local",
            "ready_for_production": False,
            "summary": {"total": 3, "passed": 1, "warnings": 1, "blockers": 1},
            "checks": [
                {
                    "key": "environment",
                    "label": "Production environment mode",
                    "status": "fail",
                    "blocking": True,
                    "detail": "ENV=local",
                    "remediation": "ENV=production",
                }
            ],
            "blocker_keys": ["environment"],
        },
    )
    response = client.get("/api/v4/operations/release-readiness", params={"strict": "true"})
    assert response.status_code == 200
    body = response.json()
    assert body["strict"] is True
    assert body["ready_for_production"] is False
    assert body["summary"]["blockers"] == 1
