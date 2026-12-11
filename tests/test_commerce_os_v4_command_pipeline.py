from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.commands import command_route, stage_command
from app.os.models import OSProduct
from app.os.outbox_dispatcher import dispatch_once, recover_stale_claims
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent
from app.os.schema import ensure_os_schema
from app.os.state import PRODUCT_STATES, transition_status
from app.os.tasks import queue_for_task


def test_domain_queue_routing_defaults():
    assert queue_for_task("catalog_sync") == "marketplace.sync"
    assert queue_for_task("order_sync") == "order.collect"
    assert queue_for_task("fulfillment_cycle") == "fulfillment"
    assert queue_for_task("pricing_watch") == "pricing"
    assert queue_for_task("settlement_sync") == "settlement"
    assert queue_for_task("listing_publish") == "dangerous"
    assert queue_for_task("order_sync", "custom") == "custom"


def test_command_routes_keep_dangerous_actions_isolated():
    assert command_route("marketplace.listing.publish") == ("listing_publish", "dangerous")
    assert command_route("supplier.order.create") == ("supplier_order", "dangerous")
    assert command_route("marketplace.price.update") == ("marketplace_command", "pricing")
    assert command_route("marketplace.stock.update") == ("marketplace_command", "inventory")
    assert command_route("marketplace.tracking.register") == ("marketplace_command", "fulfillment")
    assert command_route("automation.event.evaluate") == ("automation_event", "automation")


def test_stage_command_is_durable_and_idempotent_by_event_key():
    ensure_os_schema()
    key = f"pytest:command:{uuid4().hex}"
    first = stage_command(
        event_type="marketplace.listing.publish",
        aggregate_type="approval",
        aggregate_id="123",
        payload={"approval_id": 123},
        event_key=key,
    )
    second = stage_command(
        event_type="marketplace.listing.publish",
        aggregate_type="approval",
        aggregate_id="123",
        payload={"approval_id": 123},
        event_key=key,
    )
    assert first["outbox_event_id"] == second["outbox_event_id"]

    with get_db() as db:
        row = db.query(OSOutboxEvent).filter_by(event_key=key).first()
        assert row is not None
        assert row.status == "pending"
        db.delete(row)
        db.commit()


def test_dispatch_once_delivers_outbox_to_task_queue(monkeypatch):
    ensure_os_schema()
    key = f"pytest:dispatch:{uuid4().hex}"
    staged = stage_command(
        event_type="marketplace.listing.publish",
        aggregate_type="approval",
        aggregate_id="456",
        payload={"approval_id": 456},
        event_key=key,
    )
    calls: list[dict] = []

    def fake_enqueue(task_type, payload, *, queue_name="auto", dedupe_key=""):
        calls.append({
            "task_type": task_type,
            "payload": dict(payload),
            "queue_name": queue_name,
            "dedupe_key": dedupe_key,
        })
        return {"ok": True, "task_id": 77, "status": "queued"}

    monkeypatch.setattr("app.os.outbox_dispatcher.enqueue_task", fake_enqueue)
    result = dispatch_once(limit=100)
    assert result["dispatched"] >= 1
    call = next(x for x in calls if x["dedupe_key"] == f"outbox:{key}")
    assert call["task_type"] == "listing_publish"
    assert call["queue_name"] == "dangerous"
    assert call["payload"]["approval_id"] == 456
    assert call["payload"]["_command_event_type"] == "marketplace.listing.publish"
    assert call["payload"]["_outbox_event_id"] == staged["outbox_event_id"]

    with get_db() as db:
        row = db.get(OSOutboxEvent, staged["outbox_event_id"])
        assert row.status == "succeeded"
        db.delete(row)
        db.commit()


def test_stale_processing_outbox_claim_is_recovered():
    ensure_os_schema()
    key = f"pytest:stale:{uuid4().hex}"
    staged = stage_command(
        event_type="supplier.order.create",
        aggregate_type="approval",
        aggregate_id="789",
        payload={"approval_id": 789},
        event_key=key,
    )
    with get_db() as db:
        row = db.get(OSOutboxEvent, staged["outbox_event_id"])
        row.status = "processing"
        row.updated_at = datetime.utcnow() - timedelta(hours=1)
        db.commit()

    recovered = recover_stale_claims()
    assert recovered >= 1
    with get_db() as db:
        row = db.get(OSOutboxEvent, staged["outbox_event_id"])
        assert row.status == "retry"
        db.delete(row)
        db.commit()


def test_transition_status_writes_domain_row_and_audit_event_atomically():
    ensure_os_schema()
    sku = f"STATE-{uuid4().hex}"
    with get_db() as db:
        product = OSProduct(
            sku=sku,
            name="state test",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        product_id = int(product.id)
        transition_status(
            db,
            product,
            PRODUCT_STATES,
            "review",
            entity_type="product",
            actor="pytest",
            reason="test transition",
        )
        db.commit()

    with get_db() as db:
        product = db.get(OSProduct, product_id)
        assert product.status == "review"
        event = (
            db.query(OSStateTransitionEvent)
            .filter_by(entity_type="product", entity_id=str(product_id), to_state="review")
            .order_by(OSStateTransitionEvent.id.desc())
            .first()
        )
        assert event is not None
        assert event.actor == "pytest"
        workflow_events = db.query(OSOutboxEvent).filter_by(
            event_type="automation.event.evaluate",
            aggregate_type="product",
            aggregate_id=str(product_id),
        ).all()
        assert workflow_events
        for workflow_event in workflow_events:
            db.delete(workflow_event)
        db.delete(event)
        db.delete(product)
        db.commit()
