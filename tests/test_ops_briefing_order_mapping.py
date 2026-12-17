from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.models import (
    OSApprovalRequest,
    OSListing,
    OSListingVariant,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.operations_briefing import operations_briefing
from app.os.order_mapping import mapping_assessment, reconcile_order_item_mappings
from app.os.quality_models import OSOfferVerification
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


def test_order_mapping_auto_links_only_unambiguous_verified_graph():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"MAP-{token}",
            name="mapping product",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()

        variant = OSProductVariant(
            product_id=int(product.id),
            sku=f"MAPV-{token}",
            option_key=f"opt-{token}",
            option_json="{}",
            status="active",
        )
        db.add(variant)
        db.flush()

        supplier = OSSupplier(
            code=f"map-supplier-{token}",
            name="mapping supplier",
            enabled=True,
        )
        db.add(supplier)
        db.flush()

        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            variant_id=int(variant.id),
            supplier_product_id=f"SP-{token}",
            supplier_variant_id="v1",
            supply_price_krw=10000,
            shipping_fee_krw=3000,
            stock_qty=10,
            moq=1,
            status="active",
            last_synced_at=datetime.utcnow(),
        )
        db.add(offer)
        db.flush()

        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed=True,
            authenticity_evidence_available=True,
            verification_status="verified",
            verification_source="pytest",
            verified_at=datetime.utcnow(),
        )
        db.add(verification)

        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key="default",
            external_product_id=f"LP-{token}",
            sale_price_krw=20000,
            status="active",
        )
        db.add(listing)
        db.flush()

        listing_variant = OSListingVariant(
            listing_id=int(listing.id),
            variant_id=int(variant.id),
            active_supplier_offer_id=int(offer.id),
            external_item_id=f"LI-{token}",
            sale_price_krw=20000,
            status="active",
        )
        db.add(listing_variant)

        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"ORD-{token}",
            status="new",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()

        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"LI-{token}",
            product_id=int(product.id),
            product_name="mapping product",
            quantity=1,
            unit_sale_price_krw=20000,
            line_gross_krw=20000,
            status="new",
        )
        db.add(item)
        db.commit()

        ids = {
            "product": int(product.id),
            "variant": int(variant.id),
            "supplier": int(supplier.id),
            "offer": int(offer.id),
            "verification": int(verification.id),
            "listing": int(listing.id),
            "listing_variant": int(listing_variant.id),
            "order": int(order.id),
            "item": int(item.id),
        }

    try:
        result = reconcile_order_item_mappings(tenant_id=1, limit=1000)
        assert result["mapping_ready"] >= 1

        with get_db() as db:
            item = db.get(OSSalesOrderItem, ids["item"])
            verification = db.get(OSOfferVerification, ids["verification"])
            assert item is not None
            assert verification is not None
            assert item.listing_id == ids["listing"]
            assert item.listing_variant_id == ids["listing_variant"]
            assert item.supplier_offer_id == ids["offer"]
            assert item.exception_code == ""
            assessment = mapping_assessment(item, offer_verification=verification)
            assert assessment["mapping_score"] == 100
            assert assessment["mapping_ready"] is True

            # Once an order item has a supplier mapping, reconciliation must not
            # silently switch it even if another verified offer becomes active.
            original_offer = db.get(OSSupplierOffer, ids["offer"])
            assert original_offer is not None
            original_offer.stock_qty = 0
            second_supplier = OSSupplier(
                code=f"map-supplier-2-{token}",
                name="mapping supplier 2",
                enabled=True,
            )
            db.add(second_supplier)
            db.flush()
            second_offer = OSSupplierOffer(
                supplier_id=int(second_supplier.id),
                product_id=ids["product"],
                variant_id=ids["variant"],
                supplier_product_id=f"SP2-{token}",
                supplier_variant_id="v1",
                supply_price_krw=9000,
                shipping_fee_krw=2500,
                stock_qty=20,
                moq=1,
                status="active",
                last_synced_at=datetime.utcnow(),
            )
            db.add(second_offer)
            db.flush()
            second_verification = OSOfferVerification(
                offer_id=int(second_offer.id),
                price_known=True,
                shipping_fee_known=True,
                stock_known=True,
                moq_known=True,
                variant_identity_verified=True,
                online_sale_allowed=True,
                authenticity_evidence_available=True,
                verification_status="verified",
                verification_source="pytest",
                verified_at=datetime.utcnow(),
            )
            db.add(second_verification)
            listing_variant = db.get(OSListingVariant, ids["listing_variant"])
            assert listing_variant is not None
            listing_variant.active_supplier_offer_id = int(second_offer.id)
            db.commit()
            ids["supplier2"] = int(second_supplier.id)
            ids["offer2"] = int(second_offer.id)
            ids["verification2"] = int(second_verification.id)

        reconcile_order_item_mappings(tenant_id=1, limit=1000)
        with get_db() as db:
            item = db.get(OSSalesOrderItem, ids["item"])
            assert item is not None
            assert item.supplier_offer_id == ids["offer"]
    finally:
        with get_db() as db:
            item = db.get(OSSalesOrderItem, ids["item"])
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, ids["order"])
            if order:
                db.delete(order)
            lv = db.get(OSListingVariant, ids["listing_variant"])
            if lv:
                db.delete(lv)
            listing = db.get(OSListing, ids["listing"])
            if listing:
                db.delete(listing)
            if ids.get("verification2"):
                verification2 = db.get(OSOfferVerification, ids["verification2"])
                if verification2:
                    db.delete(verification2)
            if ids.get("offer2"):
                offer2 = db.get(OSSupplierOffer, ids["offer2"])
                if offer2:
                    db.delete(offer2)
            verification = db.get(OSOfferVerification, ids["verification"])
            if verification:
                db.delete(verification)
            offer = db.get(OSSupplierOffer, ids["offer"])
            if offer:
                db.delete(offer)
            variant = db.get(OSProductVariant, ids["variant"])
            if variant:
                db.delete(variant)
            product = db.get(OSProduct, ids["product"])
            if product:
                db.delete(product)
            if ids.get("supplier2"):
                supplier2 = db.get(OSSupplier, ids["supplier2"])
                if supplier2:
                    db.delete(supplier2)
            supplier = db.get(OSSupplier, ids["supplier"])
            if supplier:
                db.delete(supplier)
            db.commit()


def test_order_mapping_does_not_guess_between_multiple_listing_variants():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, object] = {}

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"AMB-{token}",
            name="ambiguous product",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()

        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="smartstore",
            account_key="default",
            external_product_id=f"AMB-L-{token}",
            sale_price_krw=18000,
            status="active",
        )
        db.add(listing)
        db.flush()

        variants = []
        for idx in (1, 2):
            variant = OSProductVariant(
                product_id=int(product.id),
                sku=f"AMBV-{idx}-{token}",
                option_key=f"opt-{idx}-{token}",
                option_json="{}",
                status="active",
            )
            db.add(variant)
            db.flush()
            lv = OSListingVariant(
                listing_id=int(listing.id),
                variant_id=int(variant.id),
                external_item_id=f"OTHER-{idx}-{token}",
                sale_price_krw=18000,
                status="active",
            )
            db.add(lv)
            db.flush()
            variants.append((int(variant.id), int(lv.id)))

        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"AMB-ORD-{token}",
            status="new",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"UNKNOWN-{token}",
            product_id=int(product.id),
            product_name="ambiguous product",
            quantity=1,
            unit_sale_price_krw=18000,
            line_gross_krw=18000,
            status="new",
        )
        db.add(item)
        db.commit()
        ids = {
            "product": int(product.id),
            "listing": int(listing.id),
            "variants": variants,
            "order": int(order.id),
            "item": int(item.id),
        }

    try:
        result = reconcile_order_item_mappings(tenant_id=1, limit=1000)
        assert result["ambiguous"] >= 1
        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(ids["item"]))
            assert item is not None
            assert item.listing_id == int(ids["listing"])
            assert item.listing_variant_id is None
            assert item.supplier_offer_id is None
            assert item.exception_code == "UNLINKED_LISTING_VARIANT"
    finally:
        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(ids["item"]))
            if item:
                db.delete(item)
            order = db.get(OSSalesOrder, int(ids["order"]))
            if order:
                db.delete(order)
            for variant_id, lv_id in ids["variants"]:
                lv = db.get(OSListingVariant, lv_id)
                if lv:
                    db.delete(lv)
                variant = db.get(OSProductVariant, variant_id)
                if variant:
                    db.delete(variant)
            listing = db.get(OSListing, int(ids["listing"]))
            if listing:
                db.delete(listing)
            product = db.get(OSProduct, int(ids["product"]))
            if product:
                db.delete(product)
            db.commit()


def test_operations_briefing_surfaces_dead_outbox_and_stale_approval():
    ensure_os_schema()
    token = uuid4().hex
    now = datetime.utcnow()

    with get_db() as db:
        outbox = OSOutboxEvent(
            tenant_id=1,
            event_key=f"pytest-briefing-{token}",
            event_type="marketplace.price.update",
            aggregate_type="listing",
            aggregate_id=token,
            payload_json="{}",
            status="dead",
            attempts=12,
            max_attempts=12,
            available_at=now - timedelta(hours=2),
            last_error="pytest failure",
        )
        approval = OSApprovalRequest(
            tenant_id=1,
            action_type="supplier.order",
            entity_type="order_item",
            entity_id=token,
            payload_hash="0" * 64,
            payload_json="{}",
            summary="pytest stale approval",
            risk_level="high",
            status="pending",
            requested_by="pytest",
            requested_at=now - timedelta(hours=7),
            expires_at=now + timedelta(hours=1),
        )
        db.add_all([outbox, approval])
        db.commit()
        outbox_id = int(outbox.id)
        approval_id = int(approval.id)

    try:
        briefing = operations_briefing(tenant_id=1, now=now)
        cards = {row["code"]: row for row in briefing["cards"]}
        assert cards["OUTBOX_DEAD"]["count"] >= 1
        assert cards["OUTBOX_DEAD"]["severity"] == "critical"
        assert cards["APPROVAL_STALE"]["count"] >= 1
        assert briefing["status"] == "critical"
    finally:
        with get_db() as db:
            row = db.get(OSOutboxEvent, outbox_id)
            if row:
                db.delete(row)
            row = db.get(OSApprovalRequest, approval_id)
            if row:
                db.delete(row)
            db.commit()
