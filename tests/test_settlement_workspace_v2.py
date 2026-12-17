from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.commerce_automation_models import OSChannelSettlement
from app.os.live_ops_read_model import settlement_board
from app.os.models import (
    OSFulfillment,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.settlement_truth import (
    append_settlement_entry,
    apply_ad_cost_attribution,
    recompute_settlement_summary,
    sync_settlement_total,
    try_finalize_settlement,
)


def _seed_settlement(
    *,
    platform: str = "coupang",
    gross: int = 30000,
    supply: int = 15000,
    fee: int = 3000,
    shipping: int = 0,
    ad: int = 0,
    returns: int = 0,
    tax: int = 1000,
    line_status: str = "settled",
    price_known: bool = True,
    shipping_known: bool = True,
    channel_linked: bool = True,
):
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"SETTLE-{token}",
            name=f"정산센터 테스트 {token}",
            brand="pytest",
            category="pytest",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        supplier = OSSupplier(
            code=f"onchannel-settle-{token[:10]}",
            name="OnChannel settlement test",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        db.add_all([product, supplier])
        db.flush()

        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"SUP-{token}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=supply,
            shipping_fee_krw=shipping,
            stock_qty=10,
            moq=1,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        db.flush()

        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=price_known,
            shipping_fee_known=shipping_known,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=True,

            online_sale_allowed=True,
            authenticity_evidence_known=True,
            authenticity_evidence_available=True,
            verification_status=(
                "verified" if price_known and shipping_known else "needs_review"
            ),
            verification_source="pytest",
            note="",
        )
        db.add(verification)

        order = OSSalesOrder(
            tenant_id=1,
            platform=platform,
            account_key=f"pytest-{token}",
            external_order_id=f"ORDER-{token}",
            status="completed",
        )
        db.add(order)
        db.flush()

        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"ITEM-{token}",
            product_id=int(product.id),
            supplier_offer_id=int(offer.id),
            product_name=product.name,
            quantity=1,
            unit_sale_price_krw=gross,
            status="completed",
        )
        db.add(item)
        db.flush()

        fulfillment = OSFulfillment(
            order_item_id=int(item.id),
            supplier_offer_id=int(offer.id),
            supplier_code=supplier.code,
            supplier_order_id=f"SUPORDER-{token}",
            status="completed",
            quantity=1,
            supply_cost_krw=supply,
            shipping_cost_krw=shipping,
            invoice_registered=True,
        )
        db.add(fulfillment)

        total_cost = supply + fee + shipping + ad + returns + tax
        line = OSSettlementLine(
            tenant_id=1,
            order_item_id=int(item.id),
            platform=platform,
            gross_revenue_krw=gross,
            supply_cost_krw=supply,
            platform_fee_krw=fee,
            shipping_cost_krw=shipping,
            ad_cost_krw=ad,
            return_cost_krw=returns,
            tax_cost_krw=tax,
            net_profit_krw=gross - total_cost,
            status=line_status,
            settlement_stage="estimated",
            ad_cost_attribution_status="attributed" if ad > 0 else "unattributed",
            is_finalized=False,
        )
        db.add(line)
        db.flush()

        channel_id = None
        if channel_linked:
            channel = OSChannelSettlement(
                platform=platform,
                external_key=f"CH-{token}",
                external_order_id=order.external_order_id,
                external_item_id=item.external_item_id,
                settlement_type="sale",
                recognition_date="2026-12-16",
                settlement_date="2026-12-16" if line_status == "settled" else "",
                gross_revenue_krw=gross,
                platform_fee_krw=fee,
                shipping_amount_krw=0,
                settlement_amount_krw=gross - fee,
                quantity=1,
                raw_json="{}",
            )
            db.add(channel)
            db.flush()
            channel_id = int(channel.id)

        db.commit()
        return {
            "token": token,
            "product_id": int(product.id),
            "supplier_id": int(supplier.id),
            "offer_id": int(offer.id),
            "verification_id": int(verification.id),
            "order_id": int(order.id),
            "item_id": int(item.id),
            "fulfillment_id": int(fulfillment.id),
            "line_id": int(line.id),
            "channel_id": channel_id,
            "sku": product.sku,
        }


def _cleanup(ids):
    with get_db() as db:
        if ids.get("channel_id"):
            row = db.get(OSChannelSettlement, ids["channel_id"])
            if row:
                db.delete(row)
        line = db.get(OSSettlementLine, ids["line_id"])
        if line:
            db.delete(line)
        fulfillment = db.get(OSFulfillment, ids["fulfillment_id"])
        if fulfillment:
            db.delete(fulfillment)
        item = db.get(OSSalesOrderItem, ids["item_id"])
        if item:
            db.delete(item)
        order = db.get(OSSalesOrder, ids["order_id"])
        if order:
            db.delete(order)
        verification = db.get(OSOfferVerification, ids["verification_id"])
        if verification:
            db.delete(verification)
        offer = db.get(OSSupplierOffer, ids["offer_id"])
        if offer:
            db.delete(offer)
        product = db.get(OSProduct, ids["product_id"])
        if product:
            db.delete(product)
        supplier = db.get(OSSupplier, ids["supplier_id"])
        if supplier:
            db.delete(supplier)
        db.commit()


def test_settlement_board_marks_verified_zero_shipping_as_core_complete():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        board = settlement_board(1, keyword=ids["sku"], limit=100)
        assert board["count"] == 1
        row = board["items"][0]

        assert row["core_cost_complete"] is True
        assert row["shipping_cost_krw"] == 0
        assert row["shipping_cost_known"] is True
        assert row["platform_fee_known"] is True
        assert row["channel_settlement_linked"] is True
        assert row["ad_cost_attributed"] is False
        assert row["ad_cost_status"] == "UNATTRIBUTED"
        assert row["risk"] == "PROVISIONAL"
        assert row["profit_confidence"] == "CORE_COMPLETE"
        assert row["missing_costs"] == []
        assert board["metrics"]["core_complete_lines"] == 1
        assert board["metrics"]["cost_incomplete_lines"] == 0
        assert board["policy"]["ad_zero_is_ambiguous"] is False
        assert board["policy"]["final_profit_claimed"] is False
        assert board["metrics"]["finalized_lines"] == 0
    finally:
        _cleanup(ids)


def test_settlement_board_flags_positive_profit_when_core_cost_evidence_missing():
    ids = _seed_settlement(
        fee=0,
        shipping=0,
        shipping_known=False,
        channel_linked=False,
    )
    try:
        board = settlement_board(1, keyword=ids["sku"], limit=100)
        assert board["count"] == 1
        row = board["items"][0]

        assert row["net_profit_krw"] > 0
        assert row["core_cost_complete"] is False
        assert row["risk"] == "COST_GAP"
        assert "shipping_cost" in row["missing_costs"]
        assert "platform_fee" in row["missing_costs"]
        assert row["profit_confidence"] == "LOW"

        incomplete = settlement_board(
            1,
            keyword=ids["sku"],
            completeness="INCOMPLETE",
            limit=100,
        )
        complete = settlement_board(
            1,
            keyword=ids["sku"],
            completeness="COMPLETE",
            limit=100,
        )
        assert incomplete["count"] == 1
        assert complete["count"] == 0
    finally:
        _cleanup(ids)


def test_settlement_board_negative_risk_requires_core_complete_first():
    ids = _seed_settlement(
        gross=20000,
        supply=18000,
        fee=2500,
        shipping=1000,
        tax=0,
        shipping_known=True,
        channel_linked=True,
    )
    try:
        board = settlement_board(
            1,
            keyword=ids["sku"],
            risk="NEGATIVE",
            limit=100,
        )
        assert board["count"] == 1
        row = board["items"][0]
        assert row["core_cost_complete"] is True
        assert row["net_profit_krw"] < 0
        assert row["risk"] == "NEGATIVE"
        assert board["platforms"][0]["negative_lines"] == 1
    finally:
        _cleanup(ids)


def test_settlement_board_filters_platform_status_and_keyword():
    ids = _seed_settlement(
        platform="smartstore",
        line_status="provisional",
        channel_linked=True,
    )
    try:
        visible = settlement_board(
            1,
            keyword=ids["sku"],
            platform="smartstore",
            status="provisional",
            risk="PROVISIONAL",
            limit=100,
        )
        hidden = settlement_board(
            1,
            keyword=ids["sku"],
            platform="coupang",
            limit=100,
        )
        assert visible["count"] == 1
        assert visible["items"][0]["platform"] == "smartstore"
        assert visible["items"][0]["risk"] == "PROVISIONAL"
        assert hidden["count"] == 0
    finally:
        _cleanup(ids)


def test_missing_settlement_metric_detects_non_cancelled_order_item():
    ensure_os_schema()
    baseline = settlement_board(1, limit=1)["metrics"]["missing_settlement_items"]
    token = uuid4().hex
    order_id = item_id = None
    try:
        with get_db() as db:
            order = OSSalesOrder(
                tenant_id=1,
                platform="coupang",
                account_key=f"missing-{token}",
                external_order_id=f"MISSING-{token}",
                status="completed",
            )
            db.add(order)
            db.flush()
            item = OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"MISSING-ITEM-{token}",
                product_name="정산 원장 누락 테스트",
                quantity=1,
                unit_sale_price_krw=10000,
                status="completed",
            )
            db.add(item)
            db.commit()
            order_id = int(order.id)
            item_id = int(item.id)

        current = settlement_board(1, limit=1)["metrics"]["missing_settlement_items"]
        assert current == baseline + 1
    finally:
        with get_db() as db:
            if item_id:
                row = db.get(OSSalesOrderItem, item_id)
                if row:
                    db.delete(row)
            if order_id:
                row = db.get(OSSalesOrder, order_id)
                if row:
                    db.delete(row)
            db.commit()



def test_settlement_cannot_finalize_while_ad_cost_is_unattributed():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["line_id"])
            assert line is not None
            assert line.ad_cost_attribution_status == "unattributed"
            assert try_finalize_settlement(db, line) is False
            assert line.settlement_stage == "estimated"
            assert line.is_finalized is False
            db.rollback()
    finally:
        _cleanup(ids)


def test_settlement_finalizes_only_after_explicit_not_run_ad_fact():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["line_id"])
            assert line is not None
            apply_ad_cost_attribution(
                db,
                line,
                status="not_run",
                ad_cost_krw=0,
                source_ref=f"pytest:no-ad:{ids['token']}",
            )
            assert line.is_finalized is True
            db.commit()

        board = settlement_board(1, keyword=ids["sku"], limit=100)
        row = board["items"][0]
        assert row["settlement_stage"] == "confirmed"
        assert row["is_finalized"] is True
        assert row["ad_cost_status"] == "NOT_RUN"
        assert row["profit_confidence"] == "FINAL"
        assert board["metrics"]["finalized_lines"] == 1
        assert board["metrics"]["confirmed_net_profit_krw"] == row["net_profit_krw"]
    finally:
        _cleanup(ids)


def test_append_only_delta_reconciliation_is_idempotent():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["line_id"])
            assert line is not None
            append_settlement_entry(
                db,
                tenant_id=1,
                order_item_id=ids["item_id"],
                settlement_line_id=ids["line_id"],
                fulfillment_id=ids["fulfillment_id"],
                entry_key=f"pytest:{ids['token']}:legacy-sale",
                entry_type="sale",
                amount_krw=30000,
                source_type="pytest",
                source_ref="legacy",
            )
            first = sync_settlement_total(
                db,
                tenant_id=1,
                order_item_id=ids["item_id"],
                settlement_line_id=ids["line_id"],
                fulfillment_id=ids["fulfillment_id"],
                entry_type="sale",
                target_amount_krw=31000,
                source_type="channel_settlement",
                source_ref=f"pytest:{ids['token']}",
            )
            assert first is not None
            second = sync_settlement_total(
                db,
                tenant_id=1,
                order_item_id=ids["item_id"],
                settlement_line_id=ids["line_id"],
                fulfillment_id=ids["fulfillment_id"],
                entry_type="sale",
                target_amount_krw=31000,
                source_type="channel_settlement",
                source_ref=f"pytest:{ids['token']}",
            )
            assert second is None
            recompute_settlement_summary(db, line)
            assert line.gross_revenue_krw == 31000
            db.commit()
    finally:
        _cleanup(ids)



def test_explicit_ad_attribution_updates_ledger_and_profit():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["line_id"])
            assert line is not None
            initial_profit = int(line.net_profit_krw)
            apply_ad_cost_attribution(
                db,
                line,
                status="attributed",
                ad_cost_krw=2500,
                source_ref=f"pytest:ad-report:{ids['token']}",
            )
            db.commit()
            assert line.ad_cost_krw == 2500
            assert line.net_profit_krw == initial_profit - 2500
            assert line.ad_cost_attribution_status == "attributed"
            assert line.is_finalized is True
    finally:
        _cleanup(ids)



def test_supplier_amount_mismatch_blocks_confirmed_profit():
    ids = _seed_settlement(shipping=0, shipping_known=True, channel_linked=True)
    try:
        with get_db() as db:
            line = db.get(OSSettlementLine, ids["line_id"])
            fulfillment = db.get(OSFulfillment, ids["fulfillment_id"])
            assert line is not None
            assert fulfillment is not None
            fulfillment.failure_code = "SUPPLIER_AMOUNT_MISMATCH"
            fulfillment.failure_message = "actual total differs from approved cost split"
            line.ad_cost_attribution_status = "not_run"
            assert try_finalize_settlement(db, line) is False
            assert line.is_finalized is False
            assert line.settlement_stage == "estimated"
            db.rollback()
    finally:
        _cleanup(ids)
