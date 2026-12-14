from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.auth import create_user, authenticate
from app.os.automation_engine import save_automation_rule
from app.os.automation_models import OSAutomationRule
from app.os.plans import (
    PLAN_POLICIES,
    PlanLimitError,
    consume_daily_usage,
    plan_snapshot,
)
from app.os.saas_models import OSTenant, OSTenantUsageDaily, OSUser, OSUserSession
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _tenant(plan_code: str = "free") -> tuple[int, str]:
    ensure_os_schema()
    slug = f"plan-{uuid4().hex}"
    with get_db() as db:
        row = OSTenant(
            slug=slug,
            name="Plan test tenant",
            status="active",
            plan_code=plan_code,
            settings_json="{}",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id), slug


def _cleanup(tenant_id: int) -> None:
    with get_db() as db:
        for model in (OSUserSession, OSTenantUsageDaily, OSAutomationRule, OSUser):
            rows = db.query(model).filter(model.tenant_id == int(tenant_id)).all()
            for row in rows:
                db.delete(row)
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant:
            db.delete(tenant)
        db.commit()


def test_owner_plan_remains_unlimited_for_existing_owner_environment():
    policy = PLAN_POLICIES["owner"]
    assert policy.limits["users"] is None
    assert policy.limits["workflow_rules"] is None
    assert policy.limits["ai_agent_daily"] is None
    assert "bulk_operations" in policy.features


def test_free_plan_enforces_active_user_quota():
    tenant_id, _ = _tenant("free")
    try:
        first = create_user(
            tenant_id=tenant_id,
            email="first@example.com",
            password="StrongPass!123",
            role="owner",
            display_name="First",
        )
        assert first["ok"] is True

        with pytest.raises(PlanLimitError) as exc:
            create_user(
                tenant_id=tenant_id,
                email="second@example.com",
                password="StrongPass!456",
                role="viewer",
                display_name="Second",
            )
        assert exc.value.code == "RESOURCE_QUOTA_EXCEEDED"
        assert exc.value.limit == 1
        assert exc.value.used == 1
    finally:
        _cleanup(tenant_id)


def test_free_plan_enforces_workflow_rule_quota():
    tenant_id, _ = _tenant("free")
    rule_ids: list[int] = []
    try:
        for index in range(3):
            result = save_automation_rule(
                tenant_id=tenant_id,
                name=f"free-rule-{index}-{uuid4().hex}",
                trigger_type="test.event",
                conditions=[],
                actions=[],
                risk_mode="approval",
            )
            rule_ids.append(int(result["rule_id"]))

        with pytest.raises(PlanLimitError) as exc:
            save_automation_rule(
                tenant_id=tenant_id,
                name=f"free-rule-over-{uuid4().hex}",
                trigger_type="test.event",
                conditions=[],
                actions=[],
                risk_mode="approval",
            )
        assert exc.value.code == "RESOURCE_QUOTA_EXCEEDED"
        assert exc.value.limit == 3
        assert exc.value.used == 3
    finally:
        _cleanup(tenant_id)


def test_daily_ai_usage_is_metered_and_rejects_overage():
    tenant_id, _ = _tenant("free")
    try:
        result = consume_daily_usage(
            tenant_id,
            "ai_agent_daily",
            amount=20,
        )
        assert result["used"] == 20
        assert result["remaining"] == 0

        with pytest.raises(PlanLimitError) as exc:
            consume_daily_usage(
                tenant_id,
                "ai_agent_daily",
                amount=1,
            )
        assert exc.value.code == "DAILY_QUOTA_EXCEEDED"
        assert exc.value.limit == 20
        assert exc.value.used == 20
    finally:
        _cleanup(tenant_id)


def test_billing_plan_api_returns_usage_snapshot():
    tenant_id, _ = _tenant("starter")
    try:
        response = client.get(
            "/api/v4/billing/plan",
            headers={"X-AutoSeller-Tenant": str(tenant_id)},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["plan_code"] == "starter"
        assert body["resources"]["users"]["limit"] == 3
        assert body["resources"]["workflow_rules"]["limit"] == 20
        assert body["daily_usage"]["ai_agent_daily"]["limit"] == 200
    finally:
        _cleanup(tenant_id)


def test_free_plan_blocks_bulk_operations_before_domain_mutation():
    tenant_id, slug = _tenant("free")
    password = "OperatorPass!123"
    try:
        create_user(
            tenant_id=tenant_id,
            email="operator@example.com",
            password=password,
            role="operator",
            display_name="Operator",
        )
        login = authenticate(
            tenant_slug=slug,
            email="operator@example.com",
            password=password,
        )
        response = client.post(
            "/api/v4/orders/bulk/shipment-hold",
            headers={"X-AutoSeller-Session": login["session_token"]},
            json={
                "order_item_ids": [999999999],
                "hold": True,
                "reason": "plan test",
            },
        )
        assert response.status_code == 403
        detail = response.json()["detail"]
        assert detail["code"] == "FEATURE_NOT_INCLUDED"
        assert detail["plan_code"] == "free"
    finally:
        _cleanup(tenant_id)


def test_plan_snapshot_reports_remaining_capacity():
    tenant_id, _ = _tenant("starter")
    try:
        create_user(
            tenant_id=tenant_id,
            email="owner@example.com",
            password="OwnerPass!123",
            role="owner",
            display_name="Owner",
        )
        snapshot = plan_snapshot(tenant_id)
        assert snapshot["resources"]["users"] == {
            "used": 1,
            "limit": 3,
            "remaining": 2,
        }
    finally:
        _cleanup(tenant_id)
