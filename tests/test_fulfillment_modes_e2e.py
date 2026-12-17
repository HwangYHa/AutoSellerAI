from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from app.db import get_db
from app.os.commerce_automation_models import OSChannelSettlement
from app.os.fulfillment_automation import (
    finalize_marketplace_tracking_registration,
    register_non_dropship_tracking,
)
from app.os.fulfillment_modes import update_fulfillment_profile
from app.os.models import (
    OSApprovalRequest,
    OSFulfillment,
    OSListing,
    OSListingVariant,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.operations import request_order_fulfillment
from app.os.order_mapping import mapping_assessment
from app.os.profit_simulator import simulate_listing
from app.os.schema import ensure_os_schema
from app.os.settlement_truth import (
    apply_ad_cost_attribution,
    finalization_blockers,
    try_finalize_settlement,
)


def _create_internal_product(
    *,
    token: str,
    mode: str = "stocked",
    unit_cost_krw: int | None = 10000,
    shipping_cost_krw: int | None = 3000,
    stock_qty: int | None = 5,
    unit_cost_known: bool = True,
    shipping_cost_known: bool = True,
    stock_known: bool = True,
):
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"INTERNAL-{token}",
            name=f"internal {token}",
            status="active",
            product_type="stocked" if mode == "stocked" else "dropship",
            fulfillment_mode=mode,
            content_json="{}",
        )
        db.add(product)
        db.flush()
        variant = OSProductVariant(
            product_id=int(product.id),
            sku=f"INTERNAL-V-{token}",
            option_key="__default__",
            option_json="{}",
            status="active",
            fulfillment_unit_cost_krw=unit_cost_krw if unit_cost_known else None,
            fulfillment_shipping_cost_krw=shipping_cost_krw if shipping_cost_known else None,
            fulfillment_stock_qty=stock_qty if stock_known else None,
            fulfillment_reserved_qty=0,
            fulfillment_unit_cost_known=unit_cost_known,
            fulfillment_shipping_cost_known=shipping_cost_known,
            fulfillment_stock_known=stock_known,
            fulfillment_lead_time_days=1,
        )
        db.add(variant)
        db.commit()
        return int(product.id), int(variant.id)


def _cleanup_internal_graph(ids: dict[str, int]) -> None:
    with get_db() as db:
        if ids.get("settlement"):
            row = db.get(OSSettlementLine, ids["settlement"])
            if row:
                db.delete(row)
        if ids.get("channel_settlement"):
            row = db.get(OSChannelSettlement, ids["channel_settlement"])
            if row:
                db.delete(row)
        if ids.get("fulfillment"):
            row = db.get(OSFulfillment, ids["fulfillment"])
            if row:
                db.delete(row)
        if ids.get("item"):
            row = db.get(OSSalesOrderItem, ids["item"])
            if row:
                db.delete(row)
        if ids.get("order"):
            row = db.get(OSSalesOrder, ids["order"])
            if row:
                db.delete(row)
        if ids.get("listing_variant"):
            row = db.get(OSListingVariant, ids["listing_variant"])
            if row:
                db.delete(row)
        if ids.get("listing"):
            row = db.get(OSListing, ids["listing"])
            if row:
                db.delete(row)
        if ids.get("variant"):
            row = db.get(OSProductVariant, ids["variant"])
            if row:
                db.delete(row)
        if ids.get("product"):
            row = db.get(OSProduct, ids["product"])
            if row:
                db.delete(row)
        db.commit()


def test_internal_profile_preserves_known_zero_and_unknown_as_null():
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(
        token=token,
        mode="made_to_order",
        unit_cost_krw=None,
        shipping_cost_krw=None,
        stock_qty=None,
        unit_cost_known=False,
        shipping_cost_known=False,
        stock_known=False,
    )
    ids = {"product": product_id, "variant": variant_id}
    try:
        result = update_fulfillment_profile(
            tenant_id=1,
            product_id=product_id,
            variant_id=variant_id,
            fulfillment_mode="made_to_order",
            unit_cost_krw=0,
            shipping_cost_krw=0,
            stock_qty=None,
            unit_cost_known=True,
            shipping_cost_known=True,
            stock_known=False,
            lead_time_days=3,
        )
        assert result["unit_cost_known"] is True
        assert result["shipping_cost_known"] is True
        assert result["unit_cost_krw"] == 0
        assert result["shipping_cost_krw"] == 0
        assert result["stock_known"] is False
        assert result["stock_qty"] is None

        result = update_fulfillment_profile(
            tenant_id=1,
            product_id=product_id,
            variant_id=variant_id,
            fulfillment_mode="made_to_order",
            unit_cost_krw=777,
            shipping_cost_krw=888,
            stock_qty=10,
            unit_cost_known=False,
            shipping_cost_known=False,
            stock_known=False,
        )
        assert result["unit_cost_krw"] is None
        assert result["shipping_cost_krw"] is None
        assert result["stock_qty"] is None
    finally:
        _cleanup_internal_graph(ids)


def test_stocked_fulfillment_reserves_then_commits_inventory_without_supplier_order(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(token=token)
    ids = {"product": product_id, "variant": variant_id}

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"STOCKED-{token}",
            status="new",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"ITEM-{token}",
            product_id=product_id,
            variant_id=variant_id,
            fulfillment_mode="stocked",
            product_name="stocked item",
            quantity=2,
            unit_sale_price_krw=25000,
            line_gross_krw=50000,
            status="new",
        )
        db.add(item)
        db.commit()
        ids.update(order=int(order.id), item=int(item.id))

    try:
        before_approvals = 0
        with get_db() as db:
            before_approvals = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.action_type == "supplier.order",
                OSApprovalRequest.entity_id == str(ids["item"]),
            ).count()

        result = request_order_fulfillment(
            ids["item"],
            actor="pytest",
            tenant_id=1,
        )
        assert result["ok"] is True
        assert result["requires_supplier_order"] is False
        assert result["fulfillment_mode"] == "stocked"
        fulfillment_id = int(result["fulfillment_id"])
        ids["fulfillment"] = fulfillment_id

        with get_db() as db:
            fulfillment = db.get(OSFulfillment, fulfillment_id)
            variant = db.get(OSProductVariant, variant_id)
            assert fulfillment is not None
            assert variant is not None
            assert fulfillment.supplier_offer_id is None
            assert fulfillment.supplier_order_id == ""
            assert fulfillment.status == "ordered"
            assert fulfillment.inventory_reserved_qty == 2
            assert fulfillment.supply_cost_krw == 20000
            assert fulfillment.shipping_cost_krw == 3000
            assert fulfillment.supply_cost_known is True
            assert fulfillment.shipping_cost_known is True
            assert variant.fulfillment_stock_qty == 5
            assert variant.fulfillment_reserved_qty == 2

        monkeypatch.setattr(
            "app.os.fulfillment_automation._stage_marketplace_tracking_command",
            lambda order, item, fulfillment: {
                "ok": True,
                "approval_id": 999,
                "outbox_event_id": 999,
                "reused": False,
            },
        )
        staged = register_non_dropship_tracking(
            tenant_id=1,
            fulfillment_id=fulfillment_id,
            delivery_company="pytest-delivery",
            tracking_number=f"TRACK-{token}",
        )
        assert staged["ok"] is True
        assert staged["approval_id"] == 999

        finalized = finalize_marketplace_tracking_registration(
            tenant_id=1,
            fulfillment_id=fulfillment_id,
            operation_id=999,
            actor="pytest",
        )
        assert finalized["ok"] is True
        assert finalized["invoice_registered"] is True
        assert finalized["fulfillment_status"] == "shipped"

        with get_db() as db:
            fulfillment = db.get(OSFulfillment, fulfillment_id)
            variant = db.get(OSProductVariant, variant_id)
            item = db.get(OSSalesOrderItem, ids["item"])
            assert fulfillment is not None
            assert variant is not None
            assert item is not None
            assert fulfillment.inventory_committed is True
            assert fulfillment.inventory_reserved_qty == 0
            assert variant.fulfillment_stock_qty == 3
            assert variant.fulfillment_reserved_qty == 0
            assert item.status == "shipped"

            after_approvals = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.action_type == "supplier.order",
                OSApprovalRequest.entity_id == str(ids["item"]),
            ).count()
            assert after_approvals == before_approvals
    finally:
        _cleanup_internal_graph(ids)


def test_non_dropship_mapping_does_not_require_supplier_offer():
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(token=token, mode="manual")
    ids = {"product": product_id, "variant": variant_id}
    with get_db() as db:
        listing = OSListing(
            tenant_id=1,
            product_id=product_id,
            platform="smartstore",
            account_key="default",
            external_product_id=f"LIST-{token}",
            status="active",
            sale_price_krw=20000,
        )
        db.add(listing)
        db.flush()
        lv = OSListingVariant(
            listing_id=int(listing.id),
            variant_id=variant_id,
            external_item_id=f"LVI-{token}",
            sale_price_krw=20000,
            status="active",
        )
        db.add(lv)
        db.flush()
        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"ORD-{token}",
            status="new",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"LVI-{token}",
            product_id=product_id,
            variant_id=variant_id,
            listing_id=int(listing.id),
            listing_variant_id=int(lv.id),
            supplier_offer_id=None,
            fulfillment_mode="manual",
            product_name="manual item",
            quantity=1,
            unit_sale_price_krw=20000,
            line_gross_krw=20000,
            status="ready",
        )
        db.add(item)
        db.commit()
        ids.update(
            listing=int(listing.id),
            listing_variant=int(lv.id),
            order=int(order.id),
            item=int(item.id),
        )
    try:
        with get_db() as db:
            item = db.get(OSSalesOrderItem, ids["item"])
            assert item is not None
            result = mapping_assessment(item)
            assert result["mapping_ready"] is True
            assert result["mapping_score"] == 100
            assert "UNLINKED_SUPPLIER_OFFER" not in result["mapping_issues"]
    finally:
        _cleanup_internal_graph(ids)


def test_internal_listing_profit_simulator_uses_verified_internal_cost():
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(
        token=token,
        mode="oem",
        unit_cost_krw=12000,
        shipping_cost_krw=3000,
        stock_qty=None,
        stock_known=False,
    )
    ids = {"product": product_id, "variant": variant_id}
    with get_db() as db:
        listing = OSListing(
            tenant_id=1,
            product_id=product_id,
            platform="coupang",
            account_key="default",
            external_product_id=f"OEM-{token}",
            status="active",
            sale_price_krw=30000,
        )
        db.add(listing)
        db.commit()
        ids["listing"] = int(listing.id)
    try:
        result = simulate_listing(
            tenant_id=1,
            listing_id=ids["listing"],
            target_margin_bps=2000,
        )
        assert result["ok"] is True
        assert result["fulfillment_mode"] == "oem"
        assert result["cost_source"] == "internal_profile"
        assert result["offer_id"] is None
        assert result["supply_price_krw"] == 12000
        assert result["shipping_fee_krw"] == 3000
        assert result["bep_price_krw"] > 0
    finally:
        _cleanup_internal_graph(ids)


def test_non_dropship_settlement_can_finalize_without_supplier_offer_when_cost_truth_known():
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(
        token=token,
        mode="made_to_order",
        unit_cost_krw=0,
        shipping_cost_krw=0,
        stock_qty=None,
        stock_known=False,
    )
    ids = {"product": product_id, "variant": variant_id}
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"SET-{token}",
            status="completed",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"SETI-{token}",
            product_id=product_id,
            variant_id=variant_id,
            fulfillment_mode="made_to_order",
            product_name="made to order",
            quantity=1,
            unit_sale_price_krw=20000,
            line_gross_krw=20000,
            status="completed",
        )
        db.add(item)
        db.flush()
        fulfillment = OSFulfillment(
            order_item_id=int(item.id),
            fulfillment_mode="made_to_order",
            status="completed",
            quantity=1,
            supply_cost_krw=0,
            shipping_cost_krw=0,
            supply_cost_known=True,
            shipping_cost_known=True,
            completed_at=datetime.utcnow(),
        )
        db.add(fulfillment)
        db.flush()
        line = OSSettlementLine(
            tenant_id=1,
            order_item_id=int(item.id),
            fulfillment_id=int(fulfillment.id),
            platform="coupang",
            gross_revenue_krw=20000,
            platform_fee_krw=2000,
            supply_cost_krw=0,
            shipping_cost_krw=0,
            net_profit_krw=18000,
            status="settled",
            settlement_stage="estimated",
            ad_cost_attribution_status="unattributed",
            is_finalized=False,
        )
        db.add(line)
        channel = OSChannelSettlement(
            platform="coupang",
            external_key=f"SETTLEMENT-{token}",
            external_order_id=str(order.external_order_id),
            external_item_id=str(item.external_item_id),
            settlement_type="sale",
            recognition_date="2026-12-17",
            settlement_date="2026-12-17",
            gross_revenue_krw=20000,
            platform_fee_krw=2000,
            settlement_amount_krw=18000,
            quantity=1,
            raw_json="{}",
        )
        db.add(channel)
        db.commit()
        ids.update(
            order=int(order.id),
            item=int(item.id),
            fulfillment=int(fulfillment.id),
            settlement=int(line.id),
            channel_settlement=int(channel.id),
        )

    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["settlement"])
            assert line is not None
            apply_ad_cost_attribution(
                db,
                line,
                status="not_run",
                ad_cost_krw=0,
                source_ref=f"pytest-no-ad-{token}",
            )
            db.commit()
            assert finalization_blockers(db, line) == []
            assert try_finalize_settlement(db, line) is True
            db.commit()
            assert line.is_finalized is True
            assert line.settlement_stage == "confirmed"
    finally:
        _cleanup_internal_graph(ids)


def test_non_dropship_unknown_cost_blocks_confirmed_profit():
    ensure_os_schema()
    token = uuid4().hex
    product_id, variant_id = _create_internal_product(
        token=token,
        mode="manual",
        unit_cost_krw=None,
        shipping_cost_krw=0,
        stock_qty=None,
        unit_cost_known=False,
        shipping_cost_known=True,
        stock_known=False,
    )
    ids = {"product": product_id, "variant": variant_id}
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"UNK-{token}",
            status="completed",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"UNKI-{token}",
            product_id=product_id,
            variant_id=variant_id,
            fulfillment_mode="manual",
            product_name="unknown cost",
            quantity=1,
            unit_sale_price_krw=10000,
            line_gross_krw=10000,
            status="completed",
        )
        db.add(item)
        db.flush()
        fulfillment = OSFulfillment(
            order_item_id=int(item.id),
            fulfillment_mode="manual",
            status="completed",
            quantity=1,
            supply_cost_krw=0,
            shipping_cost_krw=0,
            supply_cost_known=False,
            shipping_cost_known=True,
            completed_at=datetime.utcnow(),
        )
        db.add(fulfillment)
        db.flush()
        line = OSSettlementLine(
            tenant_id=1,
            order_item_id=int(item.id),
            fulfillment_id=int(fulfillment.id),
            platform="smartstore",
            status="settled",
            settlement_stage="estimated",
            ad_cost_attribution_status="not_run",
            is_finalized=False,
        )
        db.add(line)
        channel = OSChannelSettlement(
            platform="smartstore",
            external_key=f"UNK-SET-{token}",
            external_order_id=str(order.external_order_id),
            external_item_id=str(item.external_item_id),
            settlement_type="sale",
            recognition_date="2026-12-17",
            settlement_date="2026-12-17",
            gross_revenue_krw=10000,
            platform_fee_krw=500,
            settlement_amount_krw=9500,
            quantity=1,
            raw_json="{}",
        )
        db.add(channel)
        db.commit()
        ids.update(
            order=int(order.id),
            item=int(item.id),
            fulfillment=int(fulfillment.id),
            settlement=int(line.id),
            channel_settlement=int(channel.id),
        )

    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["settlement"])
            assert line is not None
            blockers = finalization_blockers(db, line)
            assert "supply_cost_unconfirmed" in blockers
            assert "supplier_verification_not_verified" not in blockers
            assert try_finalize_settlement(db, line) is False
            assert line.is_finalized is False
    finally:
        _cleanup_internal_graph(ids)
