from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.commerce_ops_models import OSOrderOpsState
from app.os.models import (
    OSAuditEvent,
    OSListing,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
)
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent, OSTenant
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _cleanup_order(order_id: int, item_ids: list[int]) -> None:
    with get_db() as db:
        for row in db.query(OSOrderOpsState).filter(
            OSOrderOpsState.order_item_id.in_(item_ids or [-1])
        ).all():
            db.delete(row)
        for row in db.query(OSOutboxEvent).filter(
            OSOutboxEvent.aggregate_type == "order_item",
            OSOutboxEvent.aggregate_id.in_([str(x) for x in item_ids] or ["-1"]),
        ).all():
            db.delete(row)
        for row in db.query(OSStateTransitionEvent).filter(
            OSStateTransitionEvent.entity_type == "order_item",
            OSStateTransitionEvent.entity_id.in_([str(x) for x in item_ids] or ["-1"]),
        ).all():
            db.delete(row)
        for row in db.query(OSAuditEvent).filter(
            OSAuditEvent.entity_type == "order_item",
            OSAuditEvent.entity_id.in_([str(x) for x in item_ids] or ["-1"]),
        ).all():
            db.delete(row)
        for item_id in item_ids:
            item = db.get(OSSalesOrderItem, int(item_id))
            if item:
                db.delete(item)
        order = db.get(OSSalesOrder, int(order_id))
        if order:
            db.delete(order)
        db.commit()


def test_product_detail_contract_and_tenant_isolation():
    ensure_os_schema()
    token = uuid4().hex

    with get_db() as db:
        tenant = OSTenant(
            slug=f"detail-{token}",
            name="detail tenant",
            status="active",
            plan_code="test",
            settings_json="{}",
        )
        db.add(tenant)
        db.flush()
        tenant_id = int(tenant.id)

        product = OSProduct(
            tenant_id=tenant_id,
            sku=f"DETAIL-{token}",
            name="Drawer product",
            brand="Brand",
            category="Category",
            origin="KR",
            material="Cotton",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        product_id = int(product.id)

        variant = OSProductVariant(
            product_id=product_id,
            sku=f"DETAIL-V-{token}",
            option_key="color:black",
            option_json="{}",
            barcode="",
            status="active",
        )
        listing = OSListing(
            tenant_id=tenant_id,
            product_id=product_id,
            platform="coupang",
            account_key="default",
            external_product_id=f"CP-{token}",
            status="active",
            sale_price_krw=19900,
            title="Drawer product",
            error="",
        )
        db.add_all([variant, listing])
        db.commit()
        variant_id = int(variant.id)
        listing_id = int(listing.id)

    try:
        hidden = client.get(f"/api/v4/products/{product_id}")
        assert hidden.status_code == 404

        response = client.get(
            f"/api/v4/products/{product_id}",
            headers={"X-AutoSeller-Tenant": str(tenant_id)},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["product"]["sku"] == f"DETAIL-{token}"
        assert body["product"]["origin"] == "KR"
        assert body["variants"][0]["id"] == variant_id
        assert body["listings"][0]["id"] == listing_id
        assert body["listings"][0]["sale_price_krw"] == 19900
        assert body["offers"] == []
    finally:
        with get_db() as db:
            listing = db.get(OSListing, listing_id)
            if listing:
                db.delete(listing)
            variant = db.get(OSProductVariant, variant_id)
            if variant:
                db.delete(variant)
            product = db.get(OSProduct, product_id)
            if product:
                db.delete(product)
            tenant = db.get(OSTenant, tenant_id)
            if tenant:
                db.delete(tenant)
            db.commit()


def test_order_detail_and_bulk_hold_release_contract():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"BULK-{token}",
            status="ready_to_fulfill",
            buyer_name="",
            receiver_name="테스트",
            receiver_phone="010-0000-0000",
            shipping_address="테스트 주소",
            shipping_message="문 앞",
        )
        db.add(order)
        db.flush()
        order_id = int(order.id)

        items = []
        for idx in range(2):
            item = OSSalesOrderItem(
                order_id=order_id,
                external_item_id=f"BULK-ITEM-{idx}-{token}",
                product_name=f"Bulk item {idx}",
                quantity=1,
                unit_sale_price_krw=12000 + idx,
                status="ready",
                exception_code="",
            )
            db.add(item)
            db.flush()
            items.append(int(item.id))
        db.commit()

    try:
        detail = client.get(f"/api/v4/orders/{order_id}")
        assert detail.status_code == 200
        body = detail.json()
        assert body["order"]["external_order_id"] == f"BULK-{token}"
        assert len(body["items"]) == 2
        assert body["items"][0]["shipment_hold"] is False

        held = client.post(
            "/api/v4/orders/bulk/shipment-hold",
            json={
                "order_item_ids": items,
                "hold": True,
                "reason": "pytest bulk hold",
            },
        )
        assert held.status_code == 200
        hbody = held.json()
        assert hbody["updated"] == 2
        assert set(hbody["updated_ids"]) == set(items)
        assert hbody["blocked_by_claim"] == 0

        after_hold = client.get(f"/api/v4/orders/{order_id}").json()
        assert all(row["shipment_hold"] is True for row in after_hold["items"])
        assert all(row["hold_reason"].startswith("[MANUAL]") for row in after_hold["items"])

        released = client.post(
            "/api/v4/orders/bulk/shipment-hold",
            json={
                "order_item_ids": items,
                "hold": False,
                "reason": "",
            },
        )
        assert released.status_code == 200
        assert released.json()["updated"] == 2

        after_release = client.get(f"/api/v4/orders/{order_id}").json()
        assert all(row["shipment_hold"] is False for row in after_release["items"])
    finally:
        _cleanup_order(order_id, items)


def test_bulk_release_never_overrides_claim_owned_hold():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"CLAIM-BULK-{token}",
            status="ready_to_fulfill",
            buyer_name="",
            receiver_name="",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        db.add(order)
        db.flush()
        order_id = int(order.id)
        item = OSSalesOrderItem(
            order_id=order_id,
            external_item_id=f"CLAIM-ITEM-{token}",
            product_name="Claim held item",
            quantity=1,
            unit_sale_price_krw=10000,
            status="ready",
            exception_code="",
        )
        db.add(item)
        db.flush()
        item_id = int(item.id)
        ops = OSOrderOpsState(
            order_item_id=item_id,
            shipment_hold=True,
            claim_blocked=True,
            hold_reason="[CLAIM] RETURN: customer request",
        )
        db.add(ops)
        db.commit()

    try:
        response = client.post(
            "/api/v4/orders/bulk/shipment-hold",
            json={"order_item_ids": [item_id], "hold": False, "reason": ""},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["updated"] == 0
        assert body["blocked_by_claim"] == 1
        assert body["blocked_claim_item_ids"] == [item_id]

        hold_again = client.post(
            "/api/v4/orders/bulk/shipment-hold",
            json={"order_item_ids": [item_id], "hold": True, "reason": "overwrite attempt"},
        )
        assert hold_again.status_code == 200
        assert hold_again.json()["updated"] == 0

        with get_db() as db:
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            assert ops.shipment_hold is True
            assert ops.claim_blocked is True
            assert ops.hold_reason == "[CLAIM] RETURN: customer request"
    finally:
        _cleanup_order(order_id, [item_id])


def test_bulk_route_is_not_shadowed_by_dynamic_order_route():
    response = client.post(
        "/api/v4/orders/bulk/shipment-hold",
        json={"order_item_ids": [99999999], "hold": True, "reason": "missing"},
    )
    assert response.status_code == 200
    assert response.json()["missing"] == 1
