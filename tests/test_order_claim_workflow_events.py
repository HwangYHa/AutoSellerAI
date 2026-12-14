from __future__ import annotations

import json
from uuid import uuid4

from app.db import PlatformOrder, get_db
from app.os.bridge import _sync_orders
from app.os.commerce_ops import ingest_claims
from app.os.commerce_ops_models import OSOrderClaim, OSOrderOpsState
from app.os.models import OSProduct, OSSalesOrder, OSSalesOrderItem
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent
from app.os.schema import ensure_os_schema


def test_order_bridge_emits_collection_events_and_reconciles_skipped_states():
    ensure_os_schema()
    token = uuid4().hex
    external_order_id = f"ORDER-{token}"
    external_item_id = f"ITEM-{token}"
    legacy_product_id = 700000 + int(token[:5], 16)

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"ORDER-EVENT-{token}",
            name="Order event product",
            brand="",
            category="",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        legacy = PlatformOrder(
            platform="coupang",
            platform_order_id=external_order_id,
            platform_item_id=external_item_id,
            product_id=legacy_product_id,
            product_name="Order event product",
            quantity=1,
            unit_price=15000,
            status="new",
        )
        db.add_all([product, legacy])
        db.flush()
        product_id = int(product.id)
        legacy_id = int(legacy.id)

        changed = _sync_orders(db, {legacy_product_id: product}, {})
        assert changed == (1, 1)
        db.commit()

    with get_db() as db:
        order = db.query(OSSalesOrder).filter_by(
            platform="coupang",
            external_order_id=external_order_id,
        ).first()
        assert order is not None
        item = db.query(OSSalesOrderItem).filter_by(
            order_id=order.id,
            external_item_id=external_item_id,
        ).first()
        assert item is not None
        order_id = int(order.id)
        item_id = int(item.id)
        assert order.status == "new"
        assert item.status == "ready"

        events = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.aggregate_type.in_(["order", "order_item"]),
            OSOutboxEvent.aggregate_id.in_([str(order_id), str(item_id)]),
        ).all()
        workflow_types = {
            json.loads(row.payload_json)["workflow_event_type"]
            for row in events
        }
        assert "order.collected" in workflow_types
        assert "order_item.collected" in workflow_types

        legacy = db.get(PlatformOrder, legacy_id)
        legacy.status = "completed"
        db.commit()

    with get_db() as db:
        product = db.get(OSProduct, product_id)
        changed = _sync_orders(db, {legacy_product_id: product}, {})
        assert changed == (0, 0)
        db.commit()

    try:
        with get_db() as db:
            order = db.get(OSSalesOrder, order_id)
            item = db.get(OSSalesOrderItem, item_id)
            assert order.status == "completed"
            assert item.status == "completed"

            order_transitions = db.query(OSStateTransitionEvent).filter(
                OSStateTransitionEvent.entity_type == "order",
                OSStateTransitionEvent.entity_id == str(order_id),
            ).order_by(OSStateTransitionEvent.id.asc()).all()
            assert [row.to_state for row in order_transitions][-4:] == [
                "ready_to_fulfill", "fulfilling", "shipped", "completed"
            ]

            item_transitions = db.query(OSStateTransitionEvent).filter(
                OSStateTransitionEvent.entity_type == "order_item",
                OSStateTransitionEvent.entity_id == str(item_id),
            ).order_by(OSStateTransitionEvent.id.asc()).all()
            assert [row.to_state for row in item_transitions][-4:] == [
                "approved", "ordered", "shipped", "completed"
            ]
    finally:
        with get_db() as db:
            for event in db.query(OSOutboxEvent).filter(
                OSOutboxEvent.aggregate_id.in_([str(order_id), str(item_id)]),
            ).all():
                db.delete(event)
            for event in db.query(OSStateTransitionEvent).filter(
                OSStateTransitionEvent.entity_id.in_([str(order_id), str(item_id)]),
            ).all():
                db.delete(event)
            item = db.get(OSSalesOrderItem, item_id)
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, order_id)
            if order:
                db.delete(order)
            legacy = db.get(PlatformOrder, legacy_id)
            if legacy:
                db.delete(legacy)
            product = db.get(OSProduct, product_id)
            if product:
                db.delete(product)
            db.commit()


def test_claim_ingestion_emits_only_material_lifecycle_events_and_holds_item():
    ensure_os_schema()
    token = uuid4().hex
    external_order_id = f"CLAIM-ORDER-{token}"
    external_item_id = f"CLAIM-ITEM-{token}"
    external_claim_id = f"CLAIM-{token}"

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=external_order_id,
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
            external_item_id=external_item_id,
            product_name="Claim test",
            quantity=1,
            unit_sale_price_krw=10000,
            status="ready",
            exception_code="",
        )
        db.add(item)
        db.commit()
        order_id = int(order.id)
        item_id = int(item.id)

    first = ingest_claims([{
        "platform": "coupang",
        "external_claim_id": external_claim_id,
        "external_order_id": external_order_id,
        "external_item_id": external_item_id,
        "claim_type": "return",
        "status": "requested",
        "reason": "pytest",
    }])
    assert first["inserted"] == 1
    assert first["workflow_events"] == 1
    assert first["blocked_order_items"] == 1

    same = ingest_claims([{
        "platform": "coupang",
        "external_claim_id": external_claim_id,
        "external_order_id": external_order_id,
        "external_item_id": external_item_id,
        "claim_type": "return",
        "status": "requested",
        "reason": "pytest",
    }])
    assert same["workflow_events"] == 0

    changed = ingest_claims([{
        "platform": "coupang",
        "external_claim_id": external_claim_id,
        "external_order_id": external_order_id,
        "external_item_id": external_item_id,
        "claim_type": "return",
        "status": "completed",
        "reason": "pytest",
    }])
    assert changed["workflow_events"] == 1
    assert changed["state_transitions"] == 1
    assert changed["released_order_items"] == 1

    try:
        with get_db() as db:
            claim = db.query(OSOrderClaim).filter_by(
                platform="coupang",
                external_claim_id=external_claim_id,
            ).first()
            assert claim is not None
            claim_id = int(claim.id)
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            assert ops is not None
            assert ops.claim_blocked is False
            assert ops.shipment_hold is False

            events = db.query(OSOutboxEvent).filter(
                OSOutboxEvent.aggregate_type == "claim",
                OSOutboxEvent.aggregate_id == str(claim_id),
            ).order_by(OSOutboxEvent.id.asc()).all()
            payloads = [json.loads(row.payload_json) for row in events]
            workflow_types = [row["workflow_event_type"] for row in payloads]
            assert workflow_types == [
                "claim.received", "claim.state.changed", "claim.status.changed"
            ]
            assert payloads[-1]["facts"]["previous_status"] == "requested"
            assert payloads[-1]["facts"]["status"] == "completed"
            assert claim.tenant_id == 1
            assert claim.order_id == order_id
            assert claim.order_item_id == item_id
            assert claim.raw_status == "completed"
            assert claim.resolved_at is not None
    finally:
        with get_db() as db:
            claim = db.query(OSOrderClaim).filter_by(
                platform="coupang",
                external_claim_id=external_claim_id,
            ).first()
            if claim:
                for event in db.query(OSOutboxEvent).filter(
                    OSOutboxEvent.aggregate_type == "claim",
                    OSOutboxEvent.aggregate_id == str(claim.id),
                ).all():
                    db.delete(event)
                for transition in db.query(OSStateTransitionEvent).filter(
                    OSStateTransitionEvent.entity_type == "claim",
                    OSStateTransitionEvent.entity_id == str(claim.id),
                ).all():
                    db.delete(transition)
                db.delete(claim)
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            if ops:
                db.delete(ops)
            item = db.get(OSSalesOrderItem, item_id)
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, order_id)
            if order:
                db.delete(order)
            db.commit()
