from __future__ import annotations

from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.learning import refresh_profit_learning_signals, supplier_offer_learning_score
from app.os.models import (
    OSFulfillment,
    OSLearningSignal,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.operations import _select_supplier_offer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


def test_learning_refresh_ignores_estimated_and_learns_confirmed_supplier_outcome():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}

    with get_db() as db:
        supplier = OSSupplier(code=f"learn-{token[:8]}", name="Learning Supplier")
        product = OSProduct(
            tenant_id=1,
            sku=f"LEARN-{token}",
            name="learning product",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([supplier, product])
        db.flush()
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"SUP-{token}",
            supply_price_krw=10000,
            shipping_fee_krw=3000,
            stock_qty=10,
            moq=1,
            lead_time_days=1,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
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
            unit_sale_price_krw=25000,
            status="completed",
        )
        db.add(item)
        db.flush()
        fulfillment = OSFulfillment(
            order_item_id=int(item.id),
            supplier_offer_id=int(offer.id),
            supplier_code=str(supplier.code),
            status="completed",
            quantity=1,
            supply_cost_krw=10000,
            shipping_cost_krw=3000,
            ordered_at=datetime.utcnow() - timedelta(hours=40),
            shipped_at=datetime.utcnow() - timedelta(hours=10),
            completed_at=datetime.utcnow(),
        )
        db.add(fulfillment)
        db.flush()
        line = OSSettlementLine(
            tenant_id=1,
            order_item_id=int(item.id),
            fulfillment_id=int(fulfillment.id),
            platform="coupang",
            gross_revenue_krw=25000,
            supply_cost_krw=10000,
            platform_fee_krw=2500,
            shipping_cost_krw=3000,
            ad_cost_krw=1000,
            return_cost_krw=0,
            tax_cost_krw=0,
            other_cost_krw=0,
            net_profit_krw=8500,
            status="settled",
            settlement_stage="estimated",
            ad_cost_attribution_status="attributed",
            is_finalized=False,
        )
        db.add(line)
        db.commit()
        ids = {
            "supplier": int(supplier.id),
            "product": int(product.id),
            "offer": int(offer.id),
            "order": int(order.id),
            "item": int(item.id),
            "fulfillment": int(fulfillment.id),
            "line": int(line.id),
        }

    try:
        first = refresh_profit_learning_signals(tenant_id=1)
        assert first["skipped_unfinalized"] >= 1
        with get_db() as db:
            assert db.query(OSLearningSignal).filter(
                OSLearningSignal.signal_key.like(f"settlement-1-{ids['line']}-%")
            ).count() == 0

            line = db.get(OSSettlementLine, ids["line"])
            line.settlement_stage = "confirmed"
            line.is_finalized = True
            line.finalized_at = datetime.utcnow()
            db.commit()

        second = refresh_profit_learning_signals(tenant_id=1)
        assert second["confirmed_lines_processed"] >= 1

        with get_db() as db:
            rows = db.query(OSLearningSignal).filter(
                OSLearningSignal.signal_key.like(f"settlement-1-{ids['line']}-%")
            ).all()
            by_type = {row.signal_type: row for row in rows}
            assert by_type["confirmed_net_profit_krw"].value_int == 8500
            assert by_type["confirmed_margin_bps"].value_int == 3400
            assert by_type["return_flag"].value_int == 0
            assert by_type["supplier_ship_hours"].value_int == 30
            assert by_type["supplier_delay_hours"].value_int == 6
            assert all(row.supplier_id == ids["supplier"] for row in rows)
            assert all(row.supplier_offer_id == ids["offer"] for row in rows)
    finally:
        with get_db() as db:
            for row in db.query(OSLearningSignal).filter(
                OSLearningSignal.signal_key.like(f"settlement-1-{ids.get('line', 0)}-%")
            ).all():
                db.delete(row)
            for model, key in (
                (OSSettlementLine, "line"),
                (OSFulfillment, "fulfillment"),
                (OSSalesOrderItem, "item"),
                (OSSalesOrder, "order"),
                (OSSupplierOffer, "offer"),
                (OSProduct, "product"),
                (OSSupplier, "supplier"),
            ):
                row = db.get(model, ids.get(key, 0))
                if row:
                    db.delete(row)
            db.commit()


def test_supplier_learning_never_auto_selects_with_insufficient_samples():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, list[int] | int] = {
        "suppliers": [], "offers": [], "verifications": [], "signals": []
    }

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"RANK-{token}",
            name="ranking product",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        ids["product"] = int(product.id)

        offers = []
        for idx in (1, 2):
            supplier = OSSupplier(
                code=f"rank-{idx}-{token[:8]}",
                name=f"Ranking Supplier {idx}",
            )
            db.add(supplier)
            db.flush()
            offer = OSSupplierOffer(
                supplier_id=int(supplier.id),
                product_id=int(product.id),
                supplier_product_id=f"RANK-SUP-{idx}-{token}",
                supply_price_krw=10000 + idx * 100,
                shipping_fee_krw=3000,
                stock_qty=10,
                moq=1,
                status="active",
                raw_json="{}",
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
                online_sale_allowed_known=True,

                online_sale_allowed=True,
                authenticity_evidence_known=True,
                authenticity_evidence_available=True,
                verification_status="verified",
            )
            db.add(verification)
            db.flush()
            ids["suppliers"].append(int(supplier.id))
            ids["offers"].append(int(offer.id))
            ids["verifications"].append(int(verification.id))
            offers.append(offer)

        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"RANK-ORDER-{token}",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"RANK-ITEM-{token}",
            product_id=int(product.id),
            product_name=product.name,
            quantity=1,
            unit_sale_price_krw=25000,
            status="new",
        )
        db.add(item)
        db.commit()
        ids["order"] = int(order.id)
        ids["item"] = int(item.id)

    try:
        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(ids["item"]))
            selected, error = _select_supplier_offer(db, item)
            assert selected is None
            assert error == "SUPPLIER_SELECTION_REQUIRED"

            # Only two samples per offer: still insufficient for automatic choice.
            for offer_index, offer_id in enumerate(ids["offers"]):
                supplier_id = ids["suppliers"][offer_index]
                for sample in range(2):
                    row = OSLearningSignal(
                        tenant_id=1,
                        product_id=int(ids["product"]),
                        supplier_id=int(supplier_id),
                        supplier_offer_id=int(offer_id),
                        signal_key=f"pytest-rank-{token}-{offer_id}-{sample}",
                        signal_type="confirmed_margin_bps",
                        value_int=3500 if offer_index == 0 else 2000,
                        context_json="{}",
                    )
                    db.add(row)
                    db.flush()
                    ids["signals"].append(int(row.id))
            db.commit()

        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(ids["item"]))
            selected, error = _select_supplier_offer(db, item)
            assert selected is None
            assert error == "SUPPLIER_SELECTION_REQUIRED"

            # Third confirmed sample for every candidate makes the comparison eligible.
            for offer_index, offer_id in enumerate(ids["offers"]):
                supplier_id = ids["suppliers"][offer_index]
                row = OSLearningSignal(
                    tenant_id=1,
                    product_id=int(ids["product"]),
                    supplier_id=int(supplier_id),
                    supplier_offer_id=int(offer_id),
                    signal_key=f"pytest-rank-{token}-{offer_id}-2",
                    signal_type="confirmed_margin_bps",
                    value_int=3500 if offer_index == 0 else 2000,
                    context_json="{}",
                )
                db.add(row)
                db.flush()
                ids["signals"].append(int(row.id))
            db.commit()

        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(ids["item"]))
            selected, error = _select_supplier_offer(db, item)
            assert error == ""
            assert selected is not None
            assert int(selected.id) == int(ids["offers"][0])

            score = supplier_offer_learning_score(db, int(ids["offers"][0]))
            assert score["eligible"] is True
            assert score["samples"] == 3
    finally:
        with get_db() as db:
            for value in ids["signals"]:
                row = db.get(OSLearningSignal, int(value))
                if row:
                    db.delete(row)
            for model, key in (
                (OSSalesOrderItem, "item"),
                (OSSalesOrder, "order"),
            ):
                row = db.get(model, int(ids.get(key, 0)))
                if row:
                    db.delete(row)
            for value in ids["verifications"]:
                row = db.get(OSOfferVerification, int(value))
                if row:
                    db.delete(row)
            for value in ids["offers"]:
                row = db.get(OSSupplierOffer, int(value))
                if row:
                    db.delete(row)
            row = db.get(OSProduct, int(ids.get("product", 0)))
            if row:
                db.delete(row)
            for value in ids["suppliers"]:
                row = db.get(OSSupplier, int(value))
                if row:
                    db.delete(row)
            db.commit()
