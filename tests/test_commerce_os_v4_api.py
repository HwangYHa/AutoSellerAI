from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.models import OSProduct
from app.os.saas_models import OSTenant
from app.os.schema import ensure_os_schema


client = TestClient(app)


def test_v4_meta_and_overview_contract():
    ensure_os_schema()
    meta = client.get("/api/v4/meta")
    assert meta.status_code == 200
    body = meta.json()
    assert body["api_version"] == "v4"
    assert body["tenant_id"] == 1
    assert "coupang" in body["marketplaces"]
    assert "smartstore" in body["marketplaces"]
    assert "marketplace.listing.publish" in body["command_types"]

    overview = client.get("/api/v4/overview")
    assert overview.status_code == 200
    assert set(overview.json()) == {"metrics", "attention"}


def test_v4_products_are_tenant_isolated():
    ensure_os_schema()
    slug = f"tenant-{uuid4().hex}"
    sku_default = f"V4-DEFAULT-{uuid4().hex}"
    sku_other = f"V4-OTHER-{uuid4().hex}"

    with get_db() as db:
        tenant = OSTenant(
            slug=slug,
            name="API isolation tenant",
            status="active",
            settings_json="{}",
        )
        db.add(tenant)
        db.flush()
        tenant_id = int(tenant.id)
        default_product = OSProduct(
            tenant_id=1,
            sku=sku_default,
            name="default tenant product",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        other_product = OSProduct(
            tenant_id=tenant_id,
            sku=sku_other,
            name="other tenant product",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([default_product, other_product])
        db.commit()
        default_id = int(default_product.id)
        other_id = int(other_product.id)

    try:
        default_response = client.get("/api/v4/products", params={"keyword": sku_default})
        assert default_response.status_code == 200
        default_ids = {row["id"] for row in default_response.json()["items"]}
        assert default_id in default_ids
        assert other_id not in default_ids

        other_response = client.get(
            "/api/v4/products",
            params={"keyword": sku_other},
            headers={"X-AutoSeller-Tenant": str(tenant_id)},
        )
        assert other_response.status_code == 200
        other_ids = {row["id"] for row in other_response.json()["items"]}
        assert other_id in other_ids
        assert default_id not in other_ids
    finally:
        with get_db() as db:
            for product_id in (default_id, other_id):
                row = db.get(OSProduct, product_id)
                if row:
                    db.delete(row)
            tenant = db.get(OSTenant, tenant_id)
            if tenant:
                db.delete(tenant)
            db.commit()


def test_v4_rejects_unknown_tenant():
    response = client.get(
        "/api/v4/overview",
        headers={"X-AutoSeller-Tenant": "99999999"},
    )
    assert response.status_code == 404


def test_v4_command_requires_existing_approved_request():
    response = client.post("/api/v4/commands/listing-publish/99999999")
    assert response.status_code == 404



def test_v4_fulfillment_and_pricing_boards_are_tenant_scoped_contracts():
    fulfillment = client.get("/api/v4/fulfillment", params={"limit": 20})
    assert fulfillment.status_code == 200
    fbody = fulfillment.json()
    assert set(fbody) == {"metrics", "items"}
    assert "approval_wait" in fbody["metrics"]

    pricing = client.get("/api/v4/pricing", params={"limit": 20})
    assert pricing.status_code == 200
    pbody = pricing.json()
    assert set(pbody) == {"metrics", "policy", "items", "count", "limit", "offset"}
    assert pbody["policy"]["fee_estimated"] is True
    assert "target_margin_rate" in pbody["policy"]
    assert pbody["policy"]["supplier_cost_requires_verification"] is True
    assert pbody["policy"]["max_price_increase_rate"] == 0.05



def test_v4_inventory_and_settlement_boards_are_tenant_scoped_contracts():
    inventory = client.get("/api/v4/inventory", params={"limit": 20})
    assert inventory.status_code == 200
    ibody = inventory.json()
    assert set(ibody) == {"metrics", "freshness_hours", "policy", "items", "count", "limit", "offset"}
    assert "unknown_stock" in ibody["metrics"]
    assert ibody["policy"]["verified_stock_required"] is True
    assert ibody["policy"]["stale_stock_can_mutate"] is False

    settlement = client.get("/api/v4/settlement", params={"limit": 20})
    assert settlement.status_code == 200
    sbody = settlement.json()
    assert set(sbody) == {"metrics", "policy", "platforms", "items", "count", "limit", "offset"}
    assert "net_profit_krw" in sbody["metrics"]
    assert "total_cost_krw" in sbody["metrics"]
    assert "core_complete_rate" in sbody["metrics"]
    assert sbody["policy"]["ad_zero_is_ambiguous"] is True
    assert sbody["policy"]["final_profit_claimed"] is False



def test_v4_automation_integrations_and_ai_operations_contracts():
    automation = client.get("/api/v4/automation")
    assert automation.status_code == 200
    abody = automation.json()
    assert set(abody) == {"metrics", "rules", "schedulers", "proposals", "runs"}
    assert "workflow_rules" in abody["metrics"]
    assert "workflow_runs" in abody["metrics"]

    integrations = client.get("/api/v4/integrations")
    assert integrations.status_code == 200
    ibody = integrations.json()
    assert set(ibody) == {"metrics", "marketplaces", "suppliers"}
    assert any(row["platform"] == "coupang" for row in ibody["marketplaces"])
    assert any(row["platform"] == "smartstore" for row in ibody["marketplaces"])

    ai = client.get("/api/v4/ai/operations")
    assert ai.status_code == 200
    aibody = ai.json()
    assert set(aibody) == {"providers", "metrics", "insights", "proposals", "snapshot"}
    assert "critical" in aibody["metrics"]
    assert {"inventory", "pricing", "settlement"} == set(aibody["snapshot"])


def test_v4_workflow_rule_crud_is_tenant_scoped():
    from app.os.automation_models import OSAutomationRule

    name = f"api-workflow-{uuid4().hex}"
    created = client.post(
        "/api/v4/automation/rules",
        json={
            "name": name,
            "trigger_type": "supplier.cost.changed",
            "conditions": [{"field": "margin_rate", "op": "lt", "value": 0.1}],
            "actions": [{"type": "proposal", "action_type": "marketplace.price.update"}],
            "description": "pytest",
            "risk_mode": "approval",
            "enabled": True,
            "priority": 50,
        },
    )
    assert created.status_code == 200
    rule_id = int(created.json()["rule_id"])

    try:
        board = client.get("/api/v4/automation")
        assert board.status_code == 200
        row = next(x for x in board.json()["rules"] if x["id"] == rule_id)
        assert row["name"] == name
        assert row["risk_mode"] == "approval"

        disabled = client.post(
            f"/api/v4/automation/rules/{rule_id}/enabled",
            json={"enabled": False},
        )
        assert disabled.status_code == 200
        assert disabled.json()["enabled"] is False
    finally:
        with get_db() as db:
            row = db.get(OSAutomationRule, rule_id)
            if row:
                db.delete(row)
                db.commit()



def test_v4_roadmap_and_agent_query_contracts():
    from app.os.automation_models import OSAgentConversation, OSAgentMessage

    roadmap = client.get("/api/v4/roadmap")
    assert roadmap.status_code == 200
    rbody = roadmap.json()
    assert float(rbody["overall_percent"]) == 100.0
    assert rbody["completed_phases"] == rbody["phase_count"] == len(rbody["phases"])
    assert rbody["next_tasks"] == []

    agent = client.post(
        "/api/v4/ai/agent/query",
        json={"query": "개발 진행률과 남은 작업 알려줘", "limit": 5},
    )
    assert agent.status_code == 200
    abody = agent.json()
    key = abody["conversation_id"]
    try:
        assert abody["intent"] == "roadmap"
        assert abody["ok"] is True
        assert "engineering_roadmap" in abody["grounded_on"]
    finally:
        with get_db() as db:
            conversation = db.query(OSAgentConversation).filter_by(
                tenant_id=1,
                conversation_key=key,
            ).first()
            if conversation:
                for message in db.query(OSAgentMessage).filter_by(
                    conversation_id=int(conversation.id)
                ).all():
                    db.delete(message)
                db.delete(conversation)
                db.commit()


def test_v4_agent_rejects_blank_query():
    response = client.post(
        "/api/v4/ai/agent/query",
        json={"query": "   ", "limit": 5},
    )
    assert response.status_code == 422



def test_v4_ai_proposal_approval_can_be_queued_through_outbox():
    from app.os.automation_engine import create_ai_action_proposal
    from app.os.automation_models import OSAIActionProposal
    from app.os.models import OSApprovalRequest
    from app.os.saas_models import OSOutboxEvent

    token = uuid4().hex
    proposal = create_ai_action_proposal(
        tenant_id=1,
        proposal_key=f"api-approval-{token}",
        source="pytest-api",
        title="가격 변경 승인 테스트",
        summary="v4 approval execution contract",
        action_type="marketplace.price.update",
        payload={
            "listing_id": 777001,
            "product_id": 777002,
            "platform": "coupang",
            "account_key": "default",
            "external_product_id": f"CP-{token}",
            "price_krw": 18900,
            "current_price_krw": 16900,
        },
        evidence={"pytest": True},
        risk_level="high",
        status="approval_required",
    )
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])

    try:
        actionable = client.get("/api/v4/approvals", params={"status": "actionable", "limit": 200})
        assert actionable.status_code == 200
        row = next(x for x in actionable.json()["items"] if x["id"] == approval_id)
        assert row["status"] == "pending"
        assert row["entity_type"] == "ai_proposal"

        approved = client.post(
            f"/api/v4/approvals/{approval_id}/decision",
            json={"approve": True, "actor": "pytest-api"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"

        queued = client.post(f"/api/v4/approvals/{approval_id}/execute", json={})
        assert queued.status_code == 200
        receipt = queued.json()
        assert receipt["event_type"] == "marketplace.price.update"
        assert receipt["approval_id"] == approval_id

        with get_db() as db:
            approval = db.get(OSApprovalRequest, approval_id)
            proposal_row = db.get(OSAIActionProposal, proposal_id)
            outbox = db.get(OSOutboxEvent, int(receipt["outbox_event_id"]))
            assert approval.status == "approved"
            assert proposal_row.status == "approved"
            assert outbox.status == "pending"
    finally:
        with get_db() as db:
            outbox_rows = db.query(OSOutboxEvent).filter(
                OSOutboxEvent.aggregate_type == "approval",
                OSOutboxEvent.aggregate_id == str(approval_id),
            ).all()
            for outbox in outbox_rows:
                db.delete(outbox)
            approval = db.get(OSApprovalRequest, approval_id)
            if approval:
                db.delete(approval)
            proposal_row = db.get(OSAIActionProposal, proposal_id)
            if proposal_row:
                db.delete(proposal_row)
            db.commit()


def test_v4_actionable_approvals_include_approved_retry_state():
    from app.os.approvals import request_approval
    from app.os.models import OSApprovalRequest

    token = uuid4().hex
    created = request_approval(
        tenant_id=1,
        action_type="marketplace.price.update",
        entity_type="pytest",
        entity_id=token,
        payload={
            "platform": "coupang",
            "external_product_id": f"CP-{token}",
            "price_krw": 19900,
        },
        summary="approved retry state",
        requested_by="pytest",
    )
    approval_id = int(created["approval_id"])
    try:
        assert client.post(
            f"/api/v4/approvals/{approval_id}/decision",
            json={"approve": True, "actor": "pytest"},
        ).status_code == 200

        actionable = client.get("/api/v4/approvals", params={"status": "actionable"})
        assert actionable.status_code == 200
        row = next(x for x in actionable.json()["items"] if x["id"] == approval_id)
        assert row["status"] == "approved"
    finally:
        with get_db() as db:
            row = db.get(OSApprovalRequest, approval_id)
            if row:
                db.delete(row)
            db.commit()



def test_v4_runtime_and_safe_recovery_operator_contracts(monkeypatch):
    monkeypatch.setattr(
        "app.os.api_v4.get_runtime_health",
        lambda: {
            "ok": True,
            "ready": True,
            "status": "degraded",
            "checked_at": "2026-12-11T00:00:00Z",
            "database": {"status": "ok", "dialect": "postgresql"},
            "redis": {"status": "ok"},
            "rq": {"status": "ok", "worker_count": 3, "worker_names": [], "queues": {}},
            "tasks": {
                "status": "degraded",
                "active": 2,
                "stale_queued": 0,
                "stale_running": 2,
                "failed_24h": 0,
                "orphaned_24h": 0,
                "requires_operator_attention": True,
                "reason": "stale running",
            },
            "configuration": {
                "status": "ok",
                "checks": {},
                "missing_or_invalid": [],
                "critical_missing": [],
            },
        },
    )
    runtime = client.get("/api/v4/operations/runtime")
    assert runtime.status_code == 200
    assert runtime.json()["ready"] is True
    assert runtime.json()["tasks"]["requires_operator_attention"] is True

    monkeypatch.setattr(
        "app.os.api_v4.recover_stale_safe_tasks",
        lambda **kwargs: {
            "ok": True,
            "reconciled": 0,
            "reconciled_task_ids": [],
            "orphaned": 2,
            "orphaned_task_ids": [101, 102],
            "failed": 0,
            "failed_task_ids": [],
            "kept_active": [],
        },
    )
    recovered = client.post("/api/v4/operations/tasks/recover-safe", json={})
    assert recovered.status_code == 200
    body = recovered.json()
    assert body["tenant_id"] == 1
    assert body["orphaned"] == 2



def test_v4_dead_outbox_retry_operator_contract(monkeypatch):
    monkeypatch.setattr(
        "app.os.api_v4.retry_dead_outbox_event",
        lambda **kwargs: {
            "ok": True,
            "event_id": int(kwargs["event_id"]),
            "event_type": "automation.event.evaluate",
            "status": "retry",
            "attempts": 12,
            "max_attempts": 15,
            "next_attempt_at": "2026-12-11T00:00:00",
            "task_type": "automation_event",
            "queue_name": "automation",
            "approval_id": None,
        },
    )
    response = client.post(
        "/api/v4/operations/outbox/777/retry",
        json={"actor": "pytest", "extra_attempts": 3},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["event_id"] == 777
    assert body["status"] == "retry"
    assert body["attempts"] == 12
    assert body["max_attempts"] == 15



def test_v4_agent_multi_turn_api_contract():
    from app.os.automation_models import OSAgentConversation, OSAgentMessage

    first = client.post(
        "/api/v4/ai/agent/query",
        json={"query": "개발 진행률 알려줘", "limit": 8},
    )
    assert first.status_code == 200
    first_body = first.json()
    key = first_body["conversation_id"]

    try:
        assert first_body["intent"] == "roadmap"
        assert first_body["planner"]["provider"] in {"deterministic", "claude"}
        assert len(first_body["history"]) == 2

        second = client.post(
            "/api/v4/ai/agent/query",
            json={
                "query": "그중 2개만 보여줘",
                "limit": 20,
                "conversation_id": key,
            },
        )
        assert second.status_code == 200
        second_body = second.json()
        assert second_body["conversation_id"] == key
        assert second_body["intent"] == "roadmap"
        assert second_body["planner"]["used_context"] is True
        assert second_body["planner"]["requested_limit"] == 2
        assert len(second_body["rows"]) <= 2

        history = client.get(f"/api/v4/ai/agent/conversations/{key}")
        assert history.status_code == 200
        hbody = history.json()
        assert hbody["conversation_id"] == key
        assert hbody["last_intent"] == "roadmap"
        assert len(hbody["history"]) == 4
    finally:
        with get_db() as db:
            conversation = db.query(OSAgentConversation).filter_by(
                tenant_id=1,
                conversation_key=key,
            ).first()
            if conversation:
                for message in db.query(OSAgentMessage).filter_by(
                    conversation_id=int(conversation.id)
                ).all():
                    db.delete(message)
                db.delete(conversation)
                db.commit()


def test_v4_sourcing_intelligence_contract(monkeypatch):
    captured = {}

    def fake_sourcing(keyword, **kwargs):
        captured["keyword"] = keyword
        captured.update(kwargs)
        return {
            "ok": True,
            "keyword": keyword,
            "registered_suppliers": [],
            "selected_suppliers": kwargs.get("suppliers") or [],
            "supplier_result_count": 0,
            "supplier_summary": {"connected": 0, "searched": 0, "median_landed_cost_krw": 0},
            "market": {
                "score": 0.0,
                "demand_score": 0.0,
                "trend_score": 0.0,
                "competition_penalty": 10.0,
                "signals_available": 0,
            },
            "naver_trend": {"configured": False, "available": False, "points": []},
            "naver_keyword": {"configured": False, "available": False, "related_keywords": []},
            "items": [],
            "measurement": [],
            "marketplace_mutations_performed": 0,
            "supplier_mutations_performed": 0,
        }

    monkeypatch.setattr("app.os.api_v4.sourcing_intelligence", fake_sourcing)

    response = client.get(
        "/api/v4/sourcing/intelligence",
        params={
            "keyword": "차량용 청소기",
            "suppliers": "onchannel,ownerclan",
            "min_price": 5000,
            "limit_per_supplier": 30,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["keyword"] == "차량용 청소기"
    assert captured["suppliers"] == ["onchannel", "ownerclan"]
    assert captured["min_price"] == 5000
    assert captured["limit_per_supplier"] == 30
    assert captured["include_market_signals"] is True
    assert body["marketplace_mutations_performed"] == 0
    assert body["supplier_mutations_performed"] == 0


def test_v4_connected_process_status_contract(monkeypatch):
    fake_status = {
        "progress": 0.5,
        "completed_required": 3,
        "required_total": 7,
        "connections": {"ready": True, "checks": {}},
        "counts": {"products": 10},
        "stages": [
            {
                "order": 1,
                "key": "connections",
                "title": "연결 점검",
                "description": "연결 상태",
                "page": "legacy",
                "optional": False,
                "safe_auto": False,
                "approval_required": False,
                "done": True,
                "state": "완료",
            }
        ],
    }
    monkeypatch.setattr("app.os.api_v4.get_process_status", lambda: fake_status)
    monkeypatch.setattr(
        "app.os.api_v4.get_next_stage",
        lambda status: {
            "order": 2,
            "key": "acquire",
            "title": "상품 확보 · 동기화",
            "description": "소싱",
            "approval_required": False,
        },
    )

    response = client.get("/api/v4/operations/process-status")
    assert response.status_code == 200
    body = response.json()
    assert body["completed_required"] == 3
    assert body["next_stage"]["key"] == "acquire"


def test_v4_safe_oneclick_contract_does_not_require_marketplace_mutation(monkeypatch):
    captured = {}

    def fake_run_safe_oneclick(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "steps": [
                {"key": "market_sync", "ok": True, "result": {}},
                {"key": "images", "ok": True, "result": {}},
            ],
            "status": {"progress": 1.0},
            "next_stage": None,
        }

    monkeypatch.setattr("app.os.api_v4.run_safe_oneclick", fake_run_safe_oneclick)

    response = client.post(
        "/api/v4/operations/oneclick-safe",
        json={"sync_marketplaces": True, "refresh_images": True},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert captured == {"sync_marketplaces": True, "refresh_images": True}
    assert [row["key"] for row in body["steps"]] == ["market_sync", "images"]
