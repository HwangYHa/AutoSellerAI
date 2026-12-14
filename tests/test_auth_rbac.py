from __future__ import annotations

from uuid import uuid4

import pytest

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.auth import (
    ROLE_PERMISSIONS,
    authenticate,
    bootstrap_owner,
    create_user,
    resolve_session,
    revoke_session,
    update_user_role,
    update_user_status,
)
from app.os.saas_models import OSTenant, OSUser, OSUserSession
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _tenant():
    ensure_os_schema()
    slug = f"auth-{uuid4().hex}"
    with get_db() as db:
        row = OSTenant(
            slug=slug,
            name="Auth test tenant",
            status="active",
            plan_code="owner",
            settings_json="{}",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id), slug


def _cleanup(tenant_id: int):
    with get_db() as db:
        sessions = db.query(OSUserSession).filter_by(tenant_id=int(tenant_id)).all()
        for row in sessions:
            db.delete(row)
        users = db.query(OSUser).filter_by(tenant_id=int(tenant_id)).all()
        for row in users:
            db.delete(row)
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant:
            db.delete(tenant)
        db.commit()


def test_bootstrap_login_resolve_and_revoke_session():
    tenant_id, slug = _tenant()
    password = "VeryStrong!123"
    try:
        boot = bootstrap_owner(
            tenant_id=tenant_id,
            email="Owner@Example.com",
            password=password,
            display_name="Owner",
        )
        assert boot["role"] == "owner"

        with get_db() as db:
            user = db.get(OSUser, int(boot["user_id"]))
            assert user is not None
            assert user.password_hash
            assert user.password_hash != password

        login = authenticate(
            tenant_slug=slug,
            email="owner@example.com",
            password=password,
        )
        token = login["session_token"]
        actor = resolve_session(token)
        assert actor is not None
        assert actor.tenant_id == tenant_id
        assert actor.role == "owner"
        assert actor.can("users.manage") is True

        assert revoke_session(token) is True
        assert resolve_session(token) is None
    finally:
        _cleanup(tenant_id)


def test_rbac_role_permissions_are_least_privilege():
    assert ROLE_PERMISSIONS["viewer"] == {"read"}
    assert "operate" in ROLE_PERMISSIONS["operator"]
    assert "approve" not in ROLE_PERMISSIONS["operator"]
    assert "approve" in ROLE_PERMISSIONS["admin"]
    assert "users.manage" not in ROLE_PERMISSIONS["admin"]
    assert "users.manage" in ROLE_PERMISSIONS["owner"]


def test_viewer_session_can_read_but_cannot_manage_workflows_or_users():
    tenant_id, slug = _tenant()
    password = "ViewerStrong!123"
    try:
        create_user(
            tenant_id=tenant_id,
            email="viewer@example.com",
            password=password,
            display_name="Viewer",
            role="viewer",
        )
        login = authenticate(
            tenant_slug=slug,
            email="viewer@example.com",
            password=password,
        )
        headers = {
            "X-AutoSeller-Session": login["session_token"],
            "X-AutoSeller-Tenant": str(tenant_id),
        }

        overview = client.get("/api/v4/overview", headers=headers)
        assert overview.status_code == 200

        users = client.get("/api/v4/users", headers=headers)
        assert users.status_code == 403

        workflow = client.post(
            "/api/v4/automation/rules",
            headers=headers,
            json={
                "name": "viewer forbidden",
                "trigger_type": "test.event",
                "conditions": [],
                "actions": [],
                "risk_mode": "approval",
                "enabled": True,
                "priority": 100,
            },
        )
        assert workflow.status_code == 403
    finally:
        _cleanup(tenant_id)


def test_session_tenant_cannot_be_overridden_by_header():
    tenant_id, slug = _tenant()
    password = "TenantBound!123"
    try:
        create_user(
            tenant_id=tenant_id,
            email="operator@example.com",
            password=password,
            display_name="Operator",
            role="operator",
        )
        login = authenticate(
            tenant_slug=slug,
            email="operator@example.com",
            password=password,
        )
        response = client.get(
            "/api/v4/overview",
            headers={
                "X-AutoSeller-Session": login["session_token"],
                "X-AutoSeller-Tenant": "1",
            },
        )
        assert response.status_code == 403
    finally:
        _cleanup(tenant_id)


def test_owner_can_list_and_create_tenant_users():
    tenant_id, slug = _tenant()
    password = "OwnerStrong!123"
    try:
        create_user(
            tenant_id=tenant_id,
            email="owner@example.com",
            password=password,
            display_name="Owner",
            role="owner",
        )
        login = authenticate(
            tenant_slug=slug,
            email="owner@example.com",
            password=password,
        )
        headers = {"X-AutoSeller-Session": login["session_token"]}

        created = client.post(
            "/api/v4/users",
            headers=headers,
            json={
                "email": "staff@example.com",
                "password": "StaffStrong!123",
                "display_name": "Staff",
                "role": "operator",
            },
        )
        assert created.status_code == 200
        assert created.json()["role"] == "operator"

        users = client.get("/api/v4/users", headers=headers)
        assert users.status_code == 200
        assert users.json()["count"] == 2
    finally:
        _cleanup(tenant_id)



def test_production_without_session_is_rejected(monkeypatch):
    import app.os.auth_http as auth_http

    class Settings:
        env = "production"

    monkeypatch.setattr(auth_http, "get_settings", lambda: Settings())
    try:
        auth_http.current_actor(None, None)
        assert False, "production should require a user session"
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 401


def test_viewer_agent_can_read_but_cannot_create_price_proposal():
    tenant_id, slug = _tenant()
    password = "ViewerAgent!123"
    try:
        create_user(
            tenant_id=tenant_id,
            email="agent-viewer@example.com",
            password=password,
            display_name="Agent Viewer",
            role="viewer",
        )
        login = authenticate(
            tenant_slug=slug,
            email="agent-viewer@example.com",
            password=password,
        )
        headers = {"X-AutoSeller-Session": login["session_token"]}

        read = client.post(
            "/api/v4/ai/agent/query",
            headers=headers,
            json={"query": "개발 진행률 알려줘", "limit": 5},
        )
        assert read.status_code == 200

        action = client.post(
            "/api/v4/ai/agent/query",
            headers=headers,
            json={"query": "가격 변경안 만들어줘", "limit": 5},
        )
        assert action.status_code == 403
    finally:
        _cleanup(tenant_id)



def test_last_active_owner_cannot_be_demoted_or_disabled():
    tenant_id, _slug = _tenant()
    try:
        owner = create_user(
            tenant_id=tenant_id,
            email="only-owner@example.com",
            password="OnlyOwner!123",
            display_name="Only Owner",
            role="owner",
        )
        with pytest.raises(ValueError):
            update_user_role(
                tenant_id=tenant_id,
                user_id=int(owner["user_id"]),
                role="admin",
            )
        with pytest.raises(ValueError):
            update_user_status(
                tenant_id=tenant_id,
                user_id=int(owner["user_id"]),
                status="disabled",
                actor_user_id=None,
            )
    finally:
        _cleanup(tenant_id)


def test_disabling_user_revokes_active_sessions():
    tenant_id, slug = _tenant()
    try:
        owner = create_user(
            tenant_id=tenant_id,
            email="owner2@example.com",
            password="OwnerTwo!123",
            display_name="Owner",
            role="owner",
        )
        operator = create_user(
            tenant_id=tenant_id,
            email="operator2@example.com",
            password="OperatorTwo!123",
            display_name="Operator",
            role="operator",
        )
        login = authenticate(
            tenant_slug=slug,
            email="operator2@example.com",
            password="OperatorTwo!123",
        )
        token = login["session_token"]
        assert resolve_session(token) is not None

        changed = update_user_status(
            tenant_id=tenant_id,
            user_id=int(operator["user_id"]),
            status="disabled",
            actor_user_id=int(owner["user_id"]),
        )
        assert changed["status"] == "disabled"
        assert resolve_session(token) is None
    finally:
        _cleanup(tenant_id)


def test_owner_user_management_api_updates_role_and_status():
    tenant_id, slug = _tenant()
    try:
        create_user(
            tenant_id=tenant_id,
            email="api-owner@example.com",
            password="ApiOwner!123",
            display_name="API Owner",
            role="owner",
        )
        staff = create_user(
            tenant_id=tenant_id,
            email="api-staff@example.com",
            password="ApiStaff!123",
            display_name="API Staff",
            role="viewer",
        )
        login = authenticate(
            tenant_slug=slug,
            email="api-owner@example.com",
            password="ApiOwner!123",
        )
        headers = {"X-AutoSeller-Session": login["session_token"]}

        role = client.post(
            f"/api/v4/users/{staff['user_id']}/role",
            headers=headers,
            json={"role": "operator"},
        )
        assert role.status_code == 200
        assert role.json()["role"] == "operator"

        status = client.post(
            f"/api/v4/users/{staff['user_id']}/status",
            headers=headers,
            json={"status": "disabled"},
        )
        assert status.status_code == 200
        assert status.json()["status"] == "disabled"
    finally:
        _cleanup(tenant_id)
