from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.auth import create_user
from app.os.automation_engine import save_automation_rule
from app.os.automation_models import OSAutomationRule
from app.os.saas_models import OSTenant, OSUser
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _tenant() -> tuple[int, str]:
    ensure_os_schema()
    slug = f"unlimited-{uuid4().hex}"
    with get_db() as db:
        tenant = OSTenant(
            slug=slug,
            name="Single owner unlimited test",
            status="active",
            settings_json="{}",
        )
        db.add(tenant)
        db.commit()
        db.refresh(tenant)
        return int(tenant.id), slug


def _cleanup(tenant_id: int) -> None:
    with get_db() as db:
        for row in db.query(OSAutomationRule).filter(
            OSAutomationRule.tenant_id == int(tenant_id)
        ).all():
            db.delete(row)
        for row in db.query(OSUser).filter(OSUser.tenant_id == int(tenant_id)).all():
            db.delete(row)
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant:
            db.delete(tenant)
        db.commit()


def test_tenant_has_no_plan_code_model_field():
    assert not hasattr(OSTenant, "plan_code")


def test_single_owner_mode_has_no_user_quota():
    tenant_id, _ = _tenant()
    try:
        created = []
        for index in range(6):
            row = create_user(
                tenant_id=tenant_id,
                email=f"user-{index}-{uuid4().hex}@example.com",
                password="UnlimitedPass!123",
                role="viewer",
                display_name=f"User {index}",
            )
            created.append(row)
        assert len(created) == 6
    finally:
        _cleanup(tenant_id)


def test_single_owner_mode_has_no_workflow_rule_quota():
    tenant_id, _ = _tenant()
    try:
        rule_ids = []
        for index in range(8):
            result = save_automation_rule(
                tenant_id=tenant_id,
                name=f"unlimited-rule-{index}-{uuid4().hex}",
                trigger_type="test.event",
                conditions=[],
                actions=[],
                risk_mode="approval",
            )
            rule_ids.append(int(result["rule_id"]))
        assert len(rule_ids) == 8
    finally:
        _cleanup(tenant_id)


def test_billing_plan_endpoint_is_removed():
    response = client.get("/api/v4/billing/plan")
    assert response.status_code == 404


def test_ai_agent_has_no_daily_plan_metering(monkeypatch):
    monkeypatch.setattr(
        "app.os.api_v4.query_operations_conversation",
        lambda **kwargs: {
            "ok": True,
            "query": kwargs["query"],
            "answer": "ok",
            "rows": [],
            "proposals": [],
            "requires_approval": False,
            "grounded_on": [],
            "conversation_id": "test",
            "planner": {},
            "history": [],
        },
    )
    for _ in range(25):
        response = client.post(
            "/api/v4/ai/agent/query",
            json={
                "query": "개발 진행률 알려줘",
                "limit": 3,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is True
