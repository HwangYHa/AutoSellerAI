from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.commerce_ops_models import OSOrderOpsState
from app.os.models import OSFulfillment, OSSalesOrder, OSSalesOrderItem
from app.os.schema import ensure_os_schema


client = TestClient(app)


def test_order_workspace_search_platform_and_dense_fields():
    ensure_os_schema()
    token = uuid4().hex
    product_name = f"Workspace order product {token}"

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"ORDER-{token}",
            status="ready_to_fulfill",
            buyer_name="",
            receiver_name="테스트 수취인",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        db.add(order)
        db.flush()
        order_id = int(order.id)

        item = OSSalesOrderItem(
            order_id=order_id,
            external_item_id=f"ITEM-{token}",
            product_name=product_name,
            quantity=2,
            unit_sale_price_krw=15900,
            status="ready",
            exception_code="",
        )
        db.add(item)
        db.flush()
        item_id = int(item.id)

        fulfillment = OSFulfillment(
            order_item_id=item_id,
            supplier_code="ownerclan",
            supplier_order_id=f"SUP-{token}",
            status="ordered",
            supply_cost_krw=19000,
            shipping_cost_krw=3000,
            delivery_company="",
            tracking_number="",
            invoice_registered=False,
            failure_code="",
            failure_message="",
        )
        ops = OSOrderOpsState(
            order_item_id=item_id,
            shipment_hold=True,
            claim_blocked=False,
            hold_reason="[MANUAL] pytest",
        )
        db.add_all([fulfillment, ops])
        db.commit()
        fulfillment_id = int(fulfillment.id)

    try:
        response = client.get(
            "/api/v4/orders",
            params={
                "keyword": product_name,
                "platform": "smartstore",
                "status": "ready_to_fulfill",
                "limit": 100,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        row = body["items"][0]
        assert row["id"] == order_id
        assert row["platform"] == "smartstore"
        assert row["order_item_ids"] == [item_id]
        assert row["product_names"] == [product_name]
        assert row["amount_krw"] == 31800
        assert row["supplier_codes"] == ["ownerclan"]
        assert row["fulfillment_states"] == ["ordered"]
        assert row["tracking_wait_count"] == 1
        assert row["shipment_hold_count"] == 1
        assert row["claim_blocked_count"] == 0

        wrong_platform = client.get(
            "/api/v4/orders",
            params={"keyword": product_name, "platform": "coupang"},
        )
        assert wrong_platform.status_code == 200
        assert wrong_platform.json()["items"] == []

        by_order_number = client.get(
            "/api/v4/orders",
            params={"keyword": f"ORDER-{token}"},
        )
        assert by_order_number.status_code == 200
        assert by_order_number.json()["items"][0]["id"] == order_id
    finally:
        with get_db() as db:
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            if ops:
                db.delete(ops)
            fulfillment = db.get(OSFulfillment, fulfillment_id)
            if fulfillment:
                db.delete(fulfillment)
            item = db.get(OSSalesOrderItem, item_id)
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, order_id)
            if order:
                db.delete(order)
            db.commit()
