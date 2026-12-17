from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.integrity_audit import commerce_integrity_report
from app.os.models import OSSalesOrder, OSSalesOrderItem
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


def test_integrity_audit_detects_unmapped_order_and_dead_outbox():
    ensure_os_schema()
    token = uuid4().hex
    order_id = item_id = outbox_id = 0

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"INTEGRITY-{token}",
            status="new",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"INTEGRITY-ITEM-{token}",
            product_name="integrity test",
            quantity=1,
            unit_sale_price_krw=10000,
            status="new",
        )
        db.add(item)
        outbox = OSOutboxEvent(
            tenant_id=1,
            event_key=f"integrity:{token}",
            event_type="pytest.integrity",
            aggregate_type="pytest",
            aggregate_id=token,
            correlation_id="",
            payload_json="{}",
            status="dead",
            attempts=12,
            max_attempts=12,
            last_error="pytest",
        )
        db.add(outbox)
        db.commit()
        order_id, item_id, outbox_id = int(order.id), int(item.id), int(outbox.id)

    try:
        report = commerce_integrity_report(tenant_id=1)
        assert report["ok"] is False
        assert report["issue_count"] >= 3
        assert report["unmapped_open_order_items"] >= 1
        assert report["outbox"]["dead"] >= 1
        assert report["missing_correlation"]["outbox"] >= 1
        assert report["sequences"]["supported"] is False
    finally:
        with get_db() as db:
            row = db.get(OSOutboxEvent, outbox_id)
            if row:
                db.delete(row)
            row = db.get(OSSalesOrderItem, item_id)
            if row:
                db.delete(row)
            row = db.get(OSSalesOrder, order_id)
            if row:
                db.delete(row)
            db.commit()
