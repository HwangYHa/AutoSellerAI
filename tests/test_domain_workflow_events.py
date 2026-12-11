from __future__ import annotations

import json
from uuid import uuid4

from app.db import get_db
from app.os.domain_events import stage_workflow_event
from app.os.outbox_dispatcher import dispatch_once
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


def test_workflow_event_is_staged_durably_and_dispatched(monkeypatch):
    ensure_os_schema()
    key = f"pytest:workflow-event:{uuid4().hex}"
    with get_db() as db:
        row = stage_workflow_event(
            db,
            tenant_id=1,
            workflow_event_type="inventory.observed.changed",
            aggregate_type="product",
            aggregate_id=321,
            facts={"product_id": 321, "stock": 0, "risk": "SOLD_OUT"},
            event_key=key,
        )
        event_id = int(row.id)
        db.commit()

    calls: list[dict] = []

    def fake_enqueue(task_type, payload, *, queue_name="auto", dedupe_key=""):
        calls.append({
            "task_type": task_type,
            "payload": dict(payload),
            "queue_name": queue_name,
            "dedupe_key": dedupe_key,
        })
        return {"ok": True, "task_id": 123, "status": "queued"}

    monkeypatch.setattr("app.os.outbox_dispatcher.enqueue_task", fake_enqueue)
    result = dispatch_once(limit=100)

    call = next(x for x in calls if x["dedupe_key"] == f"outbox:{key}")
    assert result["dispatched"] >= 1
    assert call["task_type"] == "automation_event"
    assert call["queue_name"] == "automation"
    assert call["payload"]["workflow_event_type"] == "inventory.observed.changed"
    assert call["payload"]["tenant_id"] == 1
    assert call["payload"]["facts"]["stock"] == 0

    with get_db() as db:
        row = db.get(OSOutboxEvent, event_id)
        assert row is not None
        assert row.status == "succeeded"
        payload = json.loads(row.payload_json)
        assert payload["facts"]["risk"] == "SOLD_OUT"
        db.delete(row)
        db.commit()


def test_workflow_event_same_key_is_idempotent():
    ensure_os_schema()
    key = f"pytest:workflow-idempotent:{uuid4().hex}"
    with get_db() as db:
        first = stage_workflow_event(
            db,
            workflow_event_type="settlement.updated",
            aggregate_type="order_item",
            aggregate_id=99,
            facts={"net_profit_krw": 1000},
            event_key=key,
        )
        first_id = int(first.id)
        second = stage_workflow_event(
            db,
            workflow_event_type="settlement.updated",
            aggregate_type="order_item",
            aggregate_id=99,
            facts={"net_profit_krw": 1000},
            event_key=key,
        )
        second_id = int(second.id)
        db.commit()

    assert first_id == second_id
    with get_db() as db:
        row = db.get(OSOutboxEvent, first_id)
        db.delete(row)
        db.commit()
