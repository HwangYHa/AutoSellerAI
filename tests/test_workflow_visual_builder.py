from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.automation_engine import (
    process_automation_event,
    save_automation_rule,
    workflow_builder_catalog,
)
from app.os.automation_models import (
    OSAIActionProposal,
    OSAutomationRule,
    OSAutomationRun,
)
from app.os.models import OSApprovalRequest
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _cleanup(rule_id: int) -> None:
    with get_db() as db:
        runs = db.query(OSAutomationRun).filter(
            OSAutomationRun.rule_id == int(rule_id)
        ).all()
        for run in runs:
            db.delete(run)

        proposals = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.evidence_json.contains(
                f'"rule_id":{int(rule_id)}'
            )
        ).all()
        proposal_ids = [str(row.id) for row in proposals]
        if proposal_ids:
            approvals = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.entity_type == "ai_proposal",
                OSApprovalRequest.entity_id.in_(proposal_ids),
            ).all()
            for approval in approvals:
                db.delete(approval)
        for proposal in proposals:
            db.delete(proposal)

        rule = db.get(OSAutomationRule, int(rule_id))
        if rule:
            db.delete(rule)
        db.commit()


def test_workflow_visual_catalog_exposes_real_events_and_hides_dangerous_tasks():
    catalog = workflow_builder_catalog()

    trigger_codes = {row["event_type"] for row in catalog["triggers"]}
    assert {
        "order.collected",
        "order_item.collected",
        "settlement.updated",
        "inventory.observed.changed",
        "claim.received",
        "tracking.registered",
    }.issubset(trigger_codes)

    safe_tasks = {row["task_type"] for row in catalog["safe_tasks"]}
    assert "order_sync" in safe_tasks
    assert "inventory_automation" in safe_tasks
    assert "listing_publish" not in safe_tasks
    assert "supplier_order" not in safe_tasks
    assert "marketplace_command" not in safe_tasks

    proposal_actions = {
        row["action_type"] for row in catalog["proposal_actions"]
    }
    assert proposal_actions == {
        "marketplace.price.update",
        "marketplace.stock.update",
        "marketplace.tracking.register",
    }

    response = client.get("/api/v4/automation/catalog")
    assert response.status_code == 200
    body = response.json()
    assert body["binding_syntax"] == "$fact.<field>"
    assert "marketplace_command" in body["dangerous_tasks_hidden"]


def test_workflow_visual_rule_rejects_unknown_fact_field_for_known_trigger():
    with pytest.raises(ValueError, match="없는 fact field"):
        save_automation_rule(
            tenant_id=1,
            name=f"pytest-invalid-field-{uuid4().hex}",
            trigger_type="settlement.updated",
            conditions=[
                {
                    "field": "not_a_real_settlement_fact",
                    "op": "eq",
                    "value": 1,
                }
            ],
            actions=[],
            risk_mode="suggest",
        )


def test_workflow_fact_bindings_create_complete_tracking_approval():
    ensure_os_schema()
    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-visual-binding-{uuid4().hex}",
        trigger_type="tracking.registered",
        conditions=[
            {"field": "platform", "op": "eq", "value": "coupang"},
        ],
        actions=[
            {
                "type": "proposal",
                "action_type": "marketplace.tracking.register",
                "title": "송장 재등록 검토",
                "risk_level": "high",
                "payload": {
                    "platform": "$fact.platform",
                    "external_order_id": "$fact.external_order_id",
                    "external_order_item_id": "$fact.external_order_item_id",
                    "delivery_company": "$fact.delivery_company",
                    "tracking_number": "$fact.tracking_number",
                },
            }
        ],
        risk_mode="approval",
    )
    rule_id = int(result["rule_id"])

    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="tracking.registered",
            facts={
                "fulfillment_id": 301,
                "order_id": 201,
                "order_item_id": 101,
                "platform": "coupang",
                "external_order_id": "ORDER-FACT-BIND",
                "external_order_item_id": "ITEM-FACT-BIND",
                "delivery_company": "CJ대한통운",
                "tracking_number": "1234567890",
                "operation_id": 401,
            },
            source_event_id="pytest-visual-builder",
        )

        assert evaluated["matched_rules"] == 1
        action = evaluated["results"][0]["actions"][0]
        assert action["kind"] == "proposal"
        assert action["status"] == "approval_required"
        assert int(action["approval_id"]) > 0
        assert not action["approval_error"]

        with get_db() as db:
            approval = db.get(OSApprovalRequest, int(action["approval_id"]))
            assert approval is not None
            assert approval.status == "pending"
            assert approval.action_type == "marketplace.tracking.register"
            assert "ORDER-FACT-BIND" in approval.payload_json
            assert "ITEM-FACT-BIND" in approval.payload_json
            assert "1234567890" in approval.payload_json
    finally:
        _cleanup(rule_id)


def test_workflow_auto_safe_task_resolves_fact_binding(monkeypatch):
    ensure_os_schema()
    calls: list[dict] = []

    def fake_enqueue(task_type, payload, *, queue_name="auto", dedupe_key=""):
        calls.append(
            {
                "task_type": task_type,
                "payload": dict(payload),
                "queue_name": queue_name,
                "dedupe_key": dedupe_key,
            }
        )
        return {"ok": True, "task_id": 999, "status": "queued"}

    monkeypatch.setattr(
        "app.os.automation_engine.enqueue_task",
        fake_enqueue,
    )

    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-visual-task-{uuid4().hex}",
        trigger_type="timer.inventory",
        conditions=[{"field": "tick", "op": "gte", "value": 1}],
        actions=[
            {
                "type": "task",
                "task_type": "order_sync",
                "payload": {"hours": "$fact.tick"},
            }
        ],
        risk_mode="auto_safe",
    )
    rule_id = int(result["rule_id"])

    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="timer.inventory",
            facts={"tick": 6},
        )
        assert evaluated["matched_rules"] == 1
        assert calls == [
            {
                "task_type": "order_sync",
                "payload": {"hours": 6},
                "queue_name": "auto",
                "dedupe_key": calls[0]["dedupe_key"],
            }
        ]
        assert calls[0]["dedupe_key"].startswith(
            f"workflow:{rule_id}:timer.inventory:0:"
        )
    finally:
        _cleanup(rule_id)


def test_workflow_rejects_binding_to_fact_not_in_trigger():
    with pytest.raises(ValueError, match="없는 fact binding"):
        save_automation_rule(
            tenant_id=1,
            name=f"pytest-invalid-binding-{uuid4().hex}",
            trigger_type="order.collected",
            conditions=[],
            actions=[
                {
                    "type": "proposal",
                    "action_type": "marketplace.price.update",
                    "payload": {
                        "platform": "$fact.platform",
                        "external_product_id": "$fact.product_id",
                        "price_krw": 19900,
                    },
                }
            ],
            risk_mode="approval",
        )
