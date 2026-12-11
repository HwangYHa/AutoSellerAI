from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.automation_engine import (
    list_ai_action_proposals,
    list_automation_runs,
    process_automation_event,
    save_automation_rule,
)
from app.os.automation_models import OSAIActionProposal, OSAutomationRule, OSAutomationRun
from app.os.models import OSApprovalRequest
from app.os.schema import ensure_os_schema


def _cleanup(rule_id: int) -> None:
    with get_db() as db:
        runs = db.query(OSAutomationRun).filter(
            OSAutomationRun.rule_id == int(rule_id)
        ).all()
        for run in runs:
            db.delete(run)
        proposals = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.evidence_json.contains(f'"rule_id":{int(rule_id)}')
        ).all()
        proposal_ids = [str(row.id) for row in proposals]
        if proposal_ids:
            approvals = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.entity_type == "ai_proposal",
                OSApprovalRequest.entity_id.in_(proposal_ids),
            ).all()
            for approval in approvals:
                db.delete(approval)
        for row in proposals:
            db.delete(row)
        rule = db.get(OSAutomationRule, int(rule_id))
        if rule:
            db.delete(rule)
        db.commit()


def test_workflow_approval_mode_creates_idempotent_action_proposal():
    ensure_os_schema()
    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-margin-{uuid4().hex}",
        trigger_type="supplier.cost.changed",
        conditions=[{"field": "margin_rate", "op": "lt", "value": 0.10}],
        actions=[{
            "type": "proposal",
            "action_type": "marketplace.price.update",
            "title": "가격 변경 검토",
            "risk_level": "high",
            "payload": {"target_margin": 0.20},
        }],
        risk_mode="approval",
    )
    rule_id = int(result["rule_id"])

    try:
        first = process_automation_event(
            tenant_id=1,
            event_type="supplier.cost.changed",
            facts={"margin_rate": 0.05, "sku": "TEST-1"},
        )
        second = process_automation_event(
            tenant_id=1,
            event_type="supplier.cost.changed",
            facts={"margin_rate": 0.05, "sku": "TEST-1"},
        )

        assert first["matched_rules"] == 1
        assert second["matched_rules"] == 1
        first_action = first["results"][0]["actions"][0]
        second_action = second["results"][0]["actions"][0]
        assert first_action["kind"] == "proposal"
        assert first_action["status"] == "approval_required"
        assert first_action["proposal_id"] == second_action["proposal_id"]

        proposals = list_ai_action_proposals(1)
        assert any(row["id"] == first_action["proposal_id"] for row in proposals)
        runs = [row for row in list_automation_runs(1) if row["rule_id"] == rule_id]
        assert len(runs) == 2
        assert all(row["status"] in {"succeeded", "partial"} for row in runs)
        assert all(row["action_count"] == 1 for row in runs)
    finally:
        _cleanup(rule_id)


def test_workflow_condition_miss_produces_no_action():
    ensure_os_schema()
    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-no-match-{uuid4().hex}",
        trigger_type="inventory.observed",
        conditions=[{"field": "stock", "op": "lte", "value": 0}],
        actions=[{"type": "proposal", "action_type": "marketplace.stock.update"}],
        risk_mode="approval",
    )
    rule_id = int(result["rule_id"])
    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="inventory.observed",
            facts={"stock": 12},
        )
        assert evaluated["matched_rules"] == 0
        assert evaluated["results"] == []
    finally:
        _cleanup(rule_id)


def test_workflow_auto_safe_enqueues_only_safe_task(monkeypatch):
    ensure_os_schema()
    calls: list[dict] = []

    def fake_enqueue(task_type, payload, *, queue_name="auto", dedupe_key=""):
        calls.append({
            "task_type": task_type,
            "payload": dict(payload),
            "queue_name": queue_name,
            "dedupe_key": dedupe_key,
        })
        return {"ok": True, "task_id": 42, "status": "queued"}

    monkeypatch.setattr("app.os.automation_engine.enqueue_task", fake_enqueue)

    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-safe-{uuid4().hex}",
        trigger_type="timer.inventory",
        conditions=[],
        actions=[{
            "type": "task",
            "task_type": "inventory_automation",
            "payload": {"confirmations": 2},
        }],
        risk_mode="auto_safe",
    )
    rule_id = int(result["rule_id"])
    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="timer.inventory",
            facts={"tick": 1},
        )
        assert evaluated["matched_rules"] == 1
        assert calls and calls[0]["task_type"] == "inventory_automation"
        assert calls[0]["queue_name"] == "auto"
        assert evaluated["results"][0]["actions"][0]["kind"] == "task"
    finally:
        _cleanup(rule_id)


def test_workflow_auto_safe_never_executes_dangerous_task(monkeypatch):
    ensure_os_schema()
    calls: list[dict] = []

    def fake_enqueue(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        return {"ok": True}

    monkeypatch.setattr("app.os.automation_engine.enqueue_task", fake_enqueue)

    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-danger-{uuid4().hex}",
        trigger_type="product.ready",
        conditions=[],
        actions=[{
            "type": "task",
            "task_type": "listing_publish",
            "payload": {"approval_id": 1},
            "risk_level": "high",
        }],
        risk_mode="auto_safe",
    )
    rule_id = int(result["rule_id"])
    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="product.ready",
            facts={"product_id": 1},
        )
        assert calls == []
        action = evaluated["results"][0]["actions"][0]
        assert action["kind"] == "proposal"
        assert action["status"] == "approval_required"
    finally:
        _cleanup(rule_id)



def test_workflow_run_records_source_event_identity():
    ensure_os_schema()
    result = save_automation_rule(
        tenant_id=1,
        name=f"pytest-run-source-{uuid4().hex}",
        trigger_type="order.collected",
        conditions=[],
        actions=[],
        risk_mode="suggest",
    )
    rule_id = int(result["rule_id"])
    try:
        evaluated = process_automation_event(
            tenant_id=1,
            event_type="order.collected",
            facts={"order_id": 123},
            source_event_id="98765",
        )
        assert evaluated["matched_rules"] == 1
        runs = [row for row in list_automation_runs(1) if row["rule_id"] == rule_id]
        assert len(runs) == 1
        assert runs[0]["source_event_id"] == "98765"
        assert runs[0]["event_type"] == "order.collected"
        assert runs[0]["status"] == "succeeded"
    finally:
        _cleanup(rule_id)
