from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.commerce_ops import ingest_claims, normalize_claim_status
from app.os.commerce_ops_models import OSOrderClaim, OSOrderOpsState
from app.os.models import OSSalesOrder, OSSalesOrderItem
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent
from app.os.schema import ensure_os_schema


def _seed_order(*, status: str = "ready_to_fulfill", item_status: str = "ready"):
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"ORDER-{token}",
            status=status,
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
            product_name="Claim lifecycle test",
            quantity=1,
            unit_sale_price_krw=15000,
            status=item_status,
            exception_code="",
        )
        db.add(item)
        db.commit()
        return int(order.id), int(item.id), order.external_order_id, item.external_item_id


def _cleanup(order_id: int, item_id: int):
    with get_db() as db:
        claims = db.query(OSOrderClaim).filter(OSOrderClaim.order_item_id == int(item_id)).all()
        claim_ids = [int(row.id) for row in claims]
        for event in db.query(OSOutboxEvent).filter(
            OSOutboxEvent.aggregate_type.in_(["claim", "order", "order_item"]),
        ).all():
            if (
                event.aggregate_id in {str(order_id), str(item_id)}
                or event.aggregate_id in {str(x) for x in claim_ids}
            ):
                db.delete(event)
        for event in db.query(OSStateTransitionEvent).filter(
            OSStateTransitionEvent.entity_id.in_(
                [str(order_id), str(item_id), *[str(x) for x in claim_ids]]
            )
        ).all():
            db.delete(event)
        ops = db.query(OSOrderOpsState).filter_by(order_item_id=int(item_id)).first()
        if ops:
            db.delete(ops)
        for claim in claims:
            db.delete(claim)
        item = db.get(OSSalesOrderItem, int(item_id))
        if item:
            db.delete(item)
        order = db.get(OSSalesOrder, int(order_id))
        if order:
            db.delete(order)
        db.commit()


def test_claim_status_normalization_preserves_canonical_meaning():
    assert normalize_claim_status("RETURN_REQUEST") == "requested"
    assert normalize_claim_status("APPROVED") == "approved"
    assert normalize_claim_status("IN_PROGRESS") == "processing"
    assert normalize_claim_status("RETURN_COMPLETE") == "completed"
    assert normalize_claim_status("REJECTED") == "rejected"
    assert normalize_claim_status("WITHDRAWN") == "cancelled"


def test_completed_cancel_claim_cancels_item_and_whole_order():
    order_id, item_id, external_order_id, external_item_id = _seed_order()
    token = uuid4().hex
    try:
        first = ingest_claims([{
            "platform": "coupang",
            "external_claim_id": f"CANCEL-{token}",
            "external_order_id": external_order_id,
            "external_item_id": external_item_id,
            "claim_type": "cancel",
            "status": "REQUESTED",
            "reason": "buyer cancel",
        }])
        assert first["blocked_order_items"] == 1

        completed = ingest_claims([{
            "platform": "coupang",
            "external_claim_id": f"CANCEL-{token}",
            "external_order_id": external_order_id,
            "external_item_id": external_item_id,
            "claim_type": "cancel",
            "status": "CANCEL_COMPLETE",
            "reason": "buyer cancel",
        }])
        assert completed["released_order_items"] == 1
        assert completed["cancelled_order_items"] == 1
        assert completed["cancelled_orders"] == 1

        with get_db() as db:
            order = db.get(OSSalesOrder, order_id)
            item = db.get(OSSalesOrderItem, item_id)
            claim = db.query(OSOrderClaim).filter_by(
                tenant_id=1,
                platform="coupang",
                external_claim_id=f"CANCEL-{token}",
            ).first()
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            assert order.status == "cancelled"
            assert item.status == "cancelled"
            assert claim.status == "completed"
            assert claim.raw_status == "CANCEL_COMPLETE"
            assert claim.resolved_at is not None
            assert ops.claim_blocked is False
            assert ops.shipment_hold is False
    finally:
        _cleanup(order_id, item_id)


def test_terminal_claim_does_not_release_hold_when_another_claim_is_active():
    order_id, item_id, external_order_id, external_item_id = _seed_order()
    token = uuid4().hex
    try:
        for suffix, claim_type in (("A", "return"), ("B", "exchange")):
            ingest_claims([{
                "platform": "coupang",
                "external_claim_id": f"{suffix}-{token}",
                "external_order_id": external_order_id,
                "external_item_id": external_item_id,
                "claim_type": claim_type,
                "status": "REQUESTED",
                "reason": "pytest",
            }])

        result = ingest_claims([{
            "platform": "coupang",
            "external_claim_id": f"A-{token}",
            "external_order_id": external_order_id,
            "external_item_id": external_item_id,
            "claim_type": "return",
            "status": "RETURN_COMPLETE",
            "reason": "pytest",
        }])
        assert result["released_order_items"] == 0

        with get_db() as db:
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            assert ops.claim_blocked is True
            assert ops.shipment_hold is True
    finally:
        _cleanup(order_id, item_id)
