from __future__ import annotations

from uuid import uuid4

from sqlalchemy import BigInteger

from app.db import Base, get_db
from app.os.learning import refresh_profit_learning_signals
from app.os.models import (
    OSLearningSignal,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.settlement_backbone import (
    compute_net_profit_krw,
    settlement_finalization_blockers,
)
from app.os.state import (
    FULFILLMENT_STATES,
    OFFER_VERIFICATION_STATES,
    SETTLEMENT_STATES,
)


def test_sqlalchemy_naming_convention_is_deterministic():
    convention = Base.metadata.naming_convention
    assert convention["ix"] == "ix_%(column_0_label)s"
    assert convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"
    assert convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"
    assert convention["fk"] == "fk_%(table_name)s_%(column_0_name)s"
    assert convention["pk"] == "pk_%(table_name)s"


def test_supplier_offer_unknown_money_is_nullable_bigint():
    table = OSSupplierOffer.__table__
    assert isinstance(table.c.supply_price_krw.type, BigInteger)
    assert isinstance(table.c.shipping_fee_krw.type, BigInteger)
    assert table.c.supply_price_krw.nullable is True
    assert table.c.shipping_fee_krw.nullable is True


def test_offer_verification_requires_explicit_verified_state_and_compliance():
    row = OSOfferVerification(
        price_known=True,
        shipping_fee_known=True,
        stock_known=True,
        moq_known=True,
        option_id_known=True,
        online_sale_allowed=True,
        authenticity_verified=True,
        verification_status="needs_review",
    )
    assert row.commercial_facts_complete() is True
    assert row.dropship_order_ready() is False

    row.verification_status = "verified"
    assert row.dropship_order_ready() is True

    row.shipping_fee_known = False
    assert row.dropship_order_ready() is False


def test_backbone_state_machines_match_safety_contract():
    assert OFFER_VERIFICATION_STATES.can("unverified", "verified")
    assert OFFER_VERIFICATION_STATES.can("unverified", "needs_review")
    assert OFFER_VERIFICATION_STATES.can("verified", "stale")
    assert not OFFER_VERIFICATION_STATES.can("verified", "unverified")
    assert FULFILLMENT_STATES.can("failed", "pending_approval")
    assert FULFILLMENT_STATES.can("failed", "approved")
    assert SETTLEMENT_STATES.can("estimated", "confirmed")
    assert not SETTLEMENT_STATES.can("confirmed", "estimated")


def test_integer_krw_profit_formula_is_exact():
    profit = compute_net_profit_krw(
        gross_sales_krw=100_000,
        supply_cost_krw=60_000,
        platform_fee_krw=10_500,
        supplier_shipping_krw=3_000,
        ad_cost_krw=5_000,
        return_cost_krw=0,
        tax_cost_krw=2_000,
        other_cost_krw=500,
    )
    assert profit == 19_000


def test_settlement_cannot_finalize_with_unattributed_ad_cost():
    line = OSSettlementLine(
        gross_sales_krw=50_000,
        supply_cost_krw=30_000,
        platform_fee_krw=5_000,
        supplier_shipping_krw=3_000,
        ad_cost_krw=0,
        ad_cost_attribution_status="unattributed",
        return_cost_krw=0,
        tax_cost_krw=0,
        other_cost_krw=0,
        settlement_stage="estimated",
        is_finalized=False,
    )
    fulfillment = type("FulfillmentFact", (), {"status": "completed"})()
    blockers = settlement_finalization_blockers(line, fulfillment)
    assert "AD_COST_UNATTRIBUTED" in blockers

    line.ad_cost_attribution_status = "not_run"
    assert settlement_finalization_blockers(line, fulfillment) == []


def test_learning_uses_only_confirmed_finalized_profit():
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}

    try:
        with get_db() as db:
            product = OSProduct(
                tenant_id=1,
                sku=f"BACKBONE-{token}",
                name="MercantOS backbone learning fixture",
                brand="",
                category="",
                origin="",
                material="",
                status="active",
                product_type="dropship",
                content_json="{}",
            )
            db.add(product)
            db.flush()

            order = OSSalesOrder(
                tenant_id=1,
                platform="coupang",
                account_key=f"pytest-{token}",
                external_order_id=f"ORDER-{token}",
                status="completed",
            )
            db.add(order)
            db.flush()

            estimated_item = OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"EST-{token}",
                product_id=int(product.id),
                product_name="estimated",
                quantity=1,
                unit_sale_price_krw=20_000,
                status="completed",
            )
            confirmed_item = OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"CONF-{token}",
                product_id=int(product.id),
                product_name="confirmed",
                quantity=1,
                unit_sale_price_krw=30_000,
                status="completed",
            )
            db.add_all([estimated_item, confirmed_item])
            db.flush()

            estimated = OSSettlementLine(
                tenant_id=1,
                order_item_id=int(estimated_item.id),
                platform="coupang",
                gross_sales_krw=20_000,
                gross_revenue_krw=20_000,
                supply_cost_krw=10_000,
                platform_fee_krw=2_000,
                supplier_shipping_krw=3_000,
                shipping_cost_krw=3_000,
                ad_cost_krw=0,
                ad_cost_attribution_status="not_run",
                return_cost_krw=0,
                tax_cost_krw=0,
                other_cost_krw=0,
                net_profit_krw=5_000,
                settlement_stage="estimated",
                is_finalized=False,
                status="provisional",
            )
            confirmed = OSSettlementLine(
                tenant_id=1,
                order_item_id=int(confirmed_item.id),
                platform="coupang",
                gross_sales_krw=30_000,
                gross_revenue_krw=30_000,
                supply_cost_krw=15_000,
                platform_fee_krw=3_000,
                supplier_shipping_krw=3_000,
                shipping_cost_krw=3_000,
                ad_cost_krw=0,
                ad_cost_attribution_status="not_run",
                return_cost_krw=0,
                tax_cost_krw=0,
                other_cost_krw=0,
                net_profit_krw=9_000,
                settlement_stage="confirmed",
                is_finalized=True,
                status="settled",
            )
            db.add_all([estimated, confirmed])
            db.commit()
            ids = {
                "product": int(product.id),
                "order": int(order.id),
                "estimated_item": int(estimated_item.id),
                "confirmed_item": int(confirmed_item.id),
                "estimated": int(estimated.id),
                "confirmed": int(confirmed.id),
            }

        result = refresh_profit_learning_signals()
        assert result["ok"] is True

        with get_db() as db:
            signals = (
                db.query(OSLearningSignal)
                .filter(OSLearningSignal.product_id == ids["product"])
                .all()
            )
            assert signals
            assert {int(row.order_item_id) for row in signals} == {ids["confirmed_item"]}
            profit_signals = [row for row in signals if row.signal_type == "net_profit_krw"]
            assert len(profit_signals) == 1
            assert profit_signals[0].confirmed_net_profit_krw == 9_000
    finally:
        if ids:
            with get_db() as db:
                for row in db.query(OSLearningSignal).filter(
                    OSLearningSignal.product_id == ids["product"]
                ).all():
                    db.delete(row)
                for key in ("confirmed", "estimated"):
                    row = db.get(OSSettlementLine, ids[key])
                    if row:
                        db.delete(row)
                for key in ("confirmed_item", "estimated_item"):
                    row = db.get(OSSalesOrderItem, ids[key])
                    if row:
                        db.delete(row)
                row = db.get(OSSalesOrder, ids["order"])
                if row:
                    db.delete(row)
                row = db.get(OSProduct, ids["product"])
                if row:
                    db.delete(row)
                db.commit()



def test_explicit_backbone_migration_identifiers_fit_postgresql_limit():
    from pathlib import Path
    import re

    text = Path(
        "migrations/versions/20261217_0014_mercantos_backbone_expand.py"
    ).read_text(encoding="utf-8")
    names = re.findall(r'"((?:fk|ix|ck|uq|pk)_[A-Za-z0-9_]+)"', text)
    assert names
    assert max(map(len, names)) <= 63, sorted(
        ((len(name), name) for name in names),
        reverse=True,
    )[:10]
