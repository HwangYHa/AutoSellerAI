from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.commands import command_route, stage_command
from app.os.models import OSProduct, OSSalesOrder, OSSalesOrderItem
from app.os.outbox_dispatcher import dispatch_once, recover_stale_claims
from app.os.outbox_recovery import retry_dead_outbox_event
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent, OSTenant
from app.os.schema import ensure_os_schema
from app.os.state import ORDER_ITEM_STATES, PRODUCT_STATES, transition_status
from app.os.tasks import queue_for_task


def test_domain_queue_routing_defaults():
    assert queue_for_task("catalog_sync") == "marketplace.sync"
    assert queue_for_task("order_sync") == "order.collect"
    assert queue_for_task("fulfillment_cycle") == "fulfillment"
    assert queue_for_task("pricing_watch") == "pricing"
    assert queue_for_task("settlement_sync") == "settlement"
    assert queue_for_task("listing_publish") == "dangerous"
    assert queue_for_task("order_sync", "custom") == "custom"
    assert queue_for_task("marketplace_command", "pricing") == "dangerous"
    assert queue_for_task("supplier_order", "procurement") == "dangerous"
    assert queue_for_task("supplier_offer_switch", "procurement") == "dangerous"


def test_command_routes_keep_dangerous_actions_isolated():
    assert command_route("marketplace.listing.publish") == ("listing_publish", "dangerous")
    assert command_route("supplier.order.create") == ("supplier_order", "dangerous")
    assert command_route("supplier.offer.switch") == ("supplier_offer_switch", "dangerous")
    assert command_route("marketplace.price.update") == ("marketplace_command", "dangerous")
    assert command_route("marketplace.stock.update") == ("marketplace_command", "dangerous")
    assert command_route("marketplace.tracking.register") == ("marketplace_command", "dangerous")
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
        correlation_id="corr-pytest-dispatch",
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
    assert call["payload"]["_tenant_id"] == 1
    assert call["payload"]["_correlation_id"] == "corr-pytest-dispatch"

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



def test_dead_outbox_operator_retry_preserves_attempt_history_and_audits():
    ensure_os_schema()
    key = f"pytest:dead-retry:{uuid4().hex}"
    staged = stage_command(
        event_type="automation.event.evaluate",
        aggregate_type="workflow",
        aggregate_id="pytest",
        payload={
            "tenant_id": 1,
            "workflow_event_type": "pytest.event",
            "facts": {"value": 1},
        },
        event_key=key,
    )
    event_id = int(staged["outbox_event_id"])

    with get_db() as db:
        row = db.get(OSOutboxEvent, event_id)
        row.status = "dead"
        row.attempts = 12
        row.max_attempts = 12
        row.last_error = "simulated broker outage"
        db.commit()

    try:
        retried = retry_dead_outbox_event(
            tenant_id=1,
            event_id=event_id,
            actor="pytest",
            extra_attempts=3,
        )
        assert retried["status"] == "retry"
        assert retried["attempts"] == 12
        assert retried["max_attempts"] == 15
        assert retried["queue_name"] == "automation"

        with get_db() as db:
            row = db.get(OSOutboxEvent, event_id)
            assert row.status == "retry"
            assert row.attempts == 12
            assert row.max_attempts == 15
            assert row.last_error == ""
            transition = (
                db.query(OSStateTransitionEvent)
                .filter_by(
                    entity_type="outbox",
                    entity_id=str(event_id),
                    from_state="dead",
                    to_state="retry",
                )
                .order_by(OSStateTransitionEvent.id.desc())
                .first()
            )
            assert transition is not None
            assert transition.actor == "pytest"
    finally:
        with get_db() as db:
            transitions = db.query(OSStateTransitionEvent).filter_by(
                entity_type="outbox",
                entity_id=str(event_id),
            ).all()
            for transition in transitions:
                db.delete(transition)
            row = db.get(OSOutboxEvent, event_id)
            if row:
                db.delete(row)
            db.commit()


def test_outbox_operator_retry_refuses_non_dead_event():
    ensure_os_schema()
    key = f"pytest:not-dead:{uuid4().hex}"
    staged = stage_command(
        event_type="automation.event.evaluate",
        aggregate_type="workflow",
        aggregate_id="pytest",
        payload={
            "tenant_id": 1,
            "workflow_event_type": "pytest.event",
            "facts": {},
        },
        event_key=key,
    )
    event_id = int(staged["outbox_event_id"])
    try:
        import pytest
        with pytest.raises(ValueError, match="dead 상태"):
            retry_dead_outbox_event(
                tenant_id=1,
                event_id=event_id,
                actor="pytest",
            )
    finally:
        with get_db() as db:
            row = db.get(OSOutboxEvent, event_id)
            if row:
                db.delete(row)
            db.commit()



def test_child_state_transition_resolves_non_default_tenant():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        tenant = OSTenant(
            slug=f"state-{token}",
            name="State tenant",
            status="active",
            settings_json="{}",
        )
        db.add(tenant)
        db.flush()
        tenant_id = int(tenant.id)

        order = OSSalesOrder(
            tenant_id=tenant_id,
            platform="coupang",
            account_key="default",
            external_order_id=f"ORDER-{token}",
            status="new",
            buyer_name="",
            receiver_name="",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"ITEM-{token}",
            product_name="tenant state test",
            quantity=1,
            unit_sale_price_krw=10000,
            status="new",
            exception_code="",
        )
        db.add(item)
        db.flush()
        item_id = int(item.id)
        order_id = int(order.id)

        transition_status(
            db,
            item,
            ORDER_ITEM_STATES,
            "ready",
            entity_type="order_item",
            actor="pytest",
            reason="tenant resolution test",
        )
        db.commit()

    try:
        with get_db() as db:
            transition = (
                db.query(OSStateTransitionEvent)
                .filter_by(entity_type="order_item", entity_id=str(item_id), to_state="ready")
                .order_by(OSStateTransitionEvent.id.desc())
                .first()
            )
            assert transition is not None
            assert int(transition.tenant_id) == tenant_id

            event = db.query(OSOutboxEvent).filter(
                OSOutboxEvent.aggregate_type == "order_item",
                OSOutboxEvent.aggregate_id == str(item_id),
            ).order_by(OSOutboxEvent.id.desc()).first()
            assert event is not None
            assert int(event.tenant_id) == tenant_id
    finally:
        with get_db() as db:
            for event in db.query(OSOutboxEvent).filter(
                OSOutboxEvent.aggregate_type == "order_item",
                OSOutboxEvent.aggregate_id == str(item_id),
            ).all():
                db.delete(event)
            for transition in db.query(OSStateTransitionEvent).filter(
                OSStateTransitionEvent.entity_type == "order_item",
                OSStateTransitionEvent.entity_id == str(item_id),
            ).all():
                db.delete(transition)
            item = db.get(OSSalesOrderItem, item_id)
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, order_id)
            if order:
                db.delete(order)
            tenant = db.get(OSTenant, tenant_id)
            if tenant:
                db.delete(tenant)
            db.commit()
