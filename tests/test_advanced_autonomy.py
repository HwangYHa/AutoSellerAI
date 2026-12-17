from __future__ import annotations

import json
from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.dangerous_guardrails import evaluate_dangerous_operation
from app.os.learning import refresh_profit_learning_signals
from app.os.models import (
    OSLearningSignal,
    OSListing,
    OSListingVariant,
    OSOperationExecution,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.profit_simulator import simulate_profitability
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_failover import evaluate_supplier_failover


def test_profit_simulator_uses_integer_bep_and_target_margin():
    result = simulate_profitability(
        sale_price_krw=15000,
        supply_price_krw=10000,
        shipping_fee_krw=3000,
        platform_fee_bps=1000,
        target_margin_bps=2000,
    )
    assert result["platform_fee_krw"] == 1500
    assert result["contribution_krw"] == 500
    assert result["bep_price_krw"] == 14450
    assert result["target_price_krw"] == 18580
    assert result["profitable"] is True
    assert result["meets_target_margin"] is False


def test_price_guardrail_blocks_change_above_twenty_percent(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    monkeypatch.setenv("DANGEROUS_MAX_PRICE_CHANGE_BPS", "2000")
    monkeypatch.setenv("DANGEROUS_MAX_MUTATIONS_PER_HOUR", "9999")
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"GR-{token}",
            name="guardrail",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key=f"gr-{token}",
            external_product_id=f"EXT-{token}",
            status="active",
            sale_price_krw=10000,
        )
        db.add(listing)
        db.commit()
        product_id = int(product.id)
        listing_id = int(listing.id)

    try:
        decision = evaluate_dangerous_operation(
            tenant_id=1,
            action_type="marketplace.price.update",
            payload={
                "platform": "coupang",
                "account_key": f"gr-{token}",
                "external_product_id": f"EXT-{token}",
                "price_krw": 12500,
            },
        )
        assert decision["allowed"] is False
        assert "price_change_limit" in decision["reasons"]
        assert decision["evidence"]["price_change_bps"] == 2500
    finally:
        with get_db() as db:
            row = db.get(OSListing, listing_id)
            if row:
                db.delete(row)
            row = db.get(OSProduct, product_id)
            if row:
                db.delete(row)
            db.commit()


def test_daily_price_guardrail_blocks_cumulative_twenty_four_hour_drift(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    monkeypatch.setenv("DANGEROUS_MAX_PRICE_CHANGE_BPS", "2000")
    monkeypatch.setenv("DANGEROUS_MAX_DAILY_PRICE_CHANGE_BPS", "2000")
    monkeypatch.setenv("DANGEROUS_MAX_MUTATIONS_PER_HOUR", "9999")

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"GD-{token}",
            name="daily guardrail",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key=f"gd-{token}",
            external_product_id=f"GDEXT-{token}",
            status="active",
            sale_price_krw=11000,
        )
        db.add(listing)
        db.flush()
        prior = OSOperationExecution(
            tenant_id=1,
            action_type="marketplace.price.update",
            entity_type="marketplace_command",
            entity_id=str(listing.id),
            idempotency_key=f"pytest-daily-price-{token}",
            status="succeeded",
            request_json=json.dumps({
                "listing_id": int(listing.id),
                "platform": "coupang",
                "account_key": f"gd-{token}",
                "external_product_id": f"GDEXT-{token}",
                "current_price_krw": 10000,
                "price_krw": 11000,
            }),
            response_json="{}",
            created_at=datetime.utcnow() - timedelta(hours=1),
            started_at=datetime.utcnow() - timedelta(hours=1),
            finished_at=datetime.utcnow() - timedelta(hours=1),
        )
        db.add(prior)
        db.commit()
        ids = {
            "product": int(product.id),
            "listing": int(listing.id),
            "operation": int(prior.id),
        }

    try:
        decision = evaluate_dangerous_operation(
            tenant_id=1,
            action_type="marketplace.price.update",
            payload={
                "listing_id": ids["listing"],
                "platform": "coupang",
                "account_key": f"gd-{token}",
                "external_product_id": f"GDEXT-{token}",
                "current_price_krw": 11000,
                "price_krw": 12100,
            },
        )
        assert decision["allowed"] is False
        assert "price_change_limit" not in decision["reasons"]
        assert "daily_price_change_limit" in decision["reasons"]
        assert decision["evidence"]["price_change_bps"] == 1000
        assert decision["evidence"]["daily_origin_price_krw"] == 10000
        assert decision["evidence"]["daily_price_change_bps"] == 2100
    finally:
        with get_db() as db:
            op = db.get(OSOperationExecution, ids["operation"])
            if op:
                db.delete(op)
            listing = db.get(OSListing, ids["listing"])
            if listing:
                db.delete(listing)
            product = db.get(OSProduct, ids["product"])
            if product:
                db.delete(product)
            db.commit()


def test_learning_uses_only_finalized_confirmed_settlement_lines():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}
    with get_db() as db:
        confirmed_product = OSProduct(
            tenant_id=1,
            sku=f"LC-{token}",
            name="confirmed learning",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        estimated_product = OSProduct(
            tenant_id=1,
            sku=f"LE-{token}",
            name="estimated learning",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([confirmed_product, estimated_product])
        db.flush()

        for idx, product in enumerate((confirmed_product, estimated_product), start=1):
            order = OSSalesOrder(
                tenant_id=1,
                platform="coupang",
                account_key="default",
                external_order_id=f"LEARN-{token}-{idx}",
                status="completed",
            )
            db.add(order)
            db.flush()
            item = OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"ITEM-{token}-{idx}",
                product_id=int(product.id),
                product_name=product.name,
                quantity=1,
                unit_sale_price_krw=20000,
                line_gross_krw=20000,
                status="completed",
            )
            db.add(item)
            db.flush()
            line = OSSettlementLine(
                tenant_id=1,
                order_item_id=int(item.id),
                platform="coupang",
                gross_revenue_krw=20000,
                supply_cost_krw=10000,
                platform_fee_krw=2000,
                shipping_cost_krw=3000,
                net_profit_krw=5000,
                status="settled",
                settlement_stage="confirmed" if idx == 1 else "estimated",
                ad_cost_attribution_status="not_run",
                is_finalized=idx == 1,
                finalized_at=datetime.utcnow() if idx == 1 else None,
            )
            db.add(line)
            db.flush()
            ids[f"product_{idx}"] = int(product.id)
            ids[f"order_{idx}"] = int(order.id)
            ids[f"item_{idx}"] = int(item.id)
            ids[f"line_{idx}"] = int(line.id)
        db.commit()

    try:
        result = refresh_profit_learning_signals(tenant_id=1)
        assert result["confirmed_lines_processed"] >= 1
        with get_db() as db:
            confirmed = db.query(OSLearningSignal).filter(
                OSLearningSignal.product_id == ids["product_1"],
                OSLearningSignal.signal_type == "confirmed_net_profit_krw",
            ).all()
            estimated = db.query(OSLearningSignal).filter(
                OSLearningSignal.product_id == ids["product_2"],
            ).all()
            assert confirmed
            assert confirmed[0].value_int == 5000
            assert estimated == []
    finally:
        with get_db() as db:
            for pid in (ids["product_1"], ids["product_2"]):
                for signal in db.query(OSLearningSignal).filter_by(product_id=pid).all():
                    db.delete(signal)
            for idx in (1, 2):
                line = db.get(OSSettlementLine, ids[f"line_{idx}"])
                if line:
                    db.delete(line)
                item = db.get(OSSalesOrderItem, ids[f"item_{idx}"])
                if item:
                    db.delete(item)
                order = db.get(OSSalesOrder, ids[f"order_{idx}"])
                if order:
                    db.delete(order)
            db.flush()
            for idx in (1, 2):
                product = db.get(OSProduct, ids[f"product_{idx}"])
                if product:
                    db.delete(product)
            db.commit()


def test_failover_recommends_verified_in_stock_alternative():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"FO-{token}",
            name="failover",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        variant = OSProductVariant(
            product_id=int(product.id),
            sku=f"FOV-{token}",
            option_key=f"opt-{token}",
            option_json="{}",
            status="active",
        )
        db.add(variant)
        db.flush()
        current_supplier = OSSupplier(code=f"cur-{token}", name="current", enabled=True)
        alternate_supplier = OSSupplier(code=f"alt-{token}", name="alternate", enabled=True)
        db.add_all([current_supplier, alternate_supplier])
        db.flush()

        current = OSSupplierOffer(
            supplier_id=int(current_supplier.id),
            product_id=int(product.id),
            variant_id=int(variant.id),
            supplier_product_id=f"CUR-{token}",
            supplier_variant_id="v1",
            supply_price_krw=10000,
            shipping_fee_krw=3000,
            stock_qty=0,
            moq=1,
            status="active",
            last_synced_at=datetime.utcnow(),
        )
        alternate = OSSupplierOffer(
            supplier_id=int(alternate_supplier.id),
            product_id=int(product.id),
            variant_id=int(variant.id),
            supplier_product_id=f"ALT-{token}",
            supplier_variant_id="v1",
            supply_price_krw=10500,
            shipping_fee_krw=2500,
            stock_qty=5,
            moq=1,
            status="active",
            last_synced_at=datetime.utcnow(),
        )
        db.add_all([current, alternate])
        db.flush()
        for offer in (current, alternate):
            db.add(OSOfferVerification(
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
            ))
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key=f"fo-{token}",
            external_product_id=f"FOEXT-{token}",
            status="active",
            sale_price_krw=20000,
        )
        db.add(listing)
        db.flush()
        listing_variant = OSListingVariant(
            listing_id=int(listing.id),
            variant_id=int(variant.id),
            active_supplier_offer_id=int(current.id),
            external_item_id=f"FOITEM-{token}",
            sale_price_krw=20000,
            status="active",
        )
        db.add(listing_variant)
        db.commit()
        ids.update({
            "product": int(product.id),
            "variant": int(variant.id),
            "supplier1": int(current_supplier.id),
            "supplier2": int(alternate_supplier.id),
            "offer1": int(current.id),
            "offer2": int(alternate.id),
            "listing": int(listing.id),
            "listing_variant": int(listing_variant.id),
        })

    try:
        result = evaluate_supplier_failover(
            tenant_id=1,
            listing_variant_id=ids["listing_variant"],
            create_proposals=False,
        )
        assert result["evaluated"] == 1
        row = result["items"][0]
        assert row["trigger"] == "active_offer_unavailable"
        assert row["recommended"]["offer_id"] == ids["offer2"]
        assert row["recommended"]["stock_qty"] == 5
    finally:
        with get_db() as db:
            lv = db.get(OSListingVariant, ids["listing_variant"])
            if lv:
                db.delete(lv)
            listing = db.get(OSListing, ids["listing"])
            if listing:
                db.delete(listing)
            for oid in (ids["offer1"], ids["offer2"]):
                verification = db.query(OSOfferVerification).filter_by(offer_id=oid).first()
                if verification:
                    db.delete(verification)
                offer = db.get(OSSupplierOffer, oid)
                if offer:
                    db.delete(offer)
            variant = db.get(OSProductVariant, ids["variant"])
            if variant:
                db.delete(variant)
            product = db.get(OSProduct, ids["product"])
            if product:
                db.delete(product)
            for sid in (ids["supplier1"], ids["supplier2"]):
                supplier = db.get(OSSupplier, sid)
                if supplier:
                    db.delete(supplier)
            db.commit()
