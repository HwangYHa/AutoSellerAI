from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.ad_cost_attribution import (
    attribute_pending_ad_costs,
    ingest_ad_cost_observation,
)
from app.os.models import (
    OSAdCostObservation,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementEntry,
    OSSettlementLine,
)
from app.os.schema import ensure_os_schema


def _cleanup_order(order_id: int):
    with get_db() as db:
        items = db.query(OSSalesOrderItem).filter_by(order_id=int(order_id)).all()
        item_ids = [int(row.id) for row in items]
        observations = db.query(OSAdCostObservation).filter(
            OSAdCostObservation.attributed_order_item_id.in_(item_ids)
        ).all() if item_ids else []
        for row in observations:
            db.delete(row)
        if item_ids:
            for row in db.query(OSSettlementEntry).filter(
                OSSettlementEntry.order_item_id.in_(item_ids)
            ).all():
                db.delete(row)
            for row in db.query(OSSettlementLine).filter(
                OSSettlementLine.order_item_id.in_(item_ids)
            ).all():
                db.delete(row)
        for row in items:
            db.delete(row)
        order = db.get(OSSalesOrder, int(order_id))
        if order:
            db.delete(order)
        db.commit()


def test_ad_observations_are_idempotent_and_cumulative_by_exact_item():
    ensure_os_schema()
    token = uuid4().hex
    order_id = item_id = line_id = 0

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"AD-ORDER-{token}",
            status="completed",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"AD-ITEM-{token}",
            product_name="ad attribution product",
            quantity=1,
            unit_sale_price_krw=20000,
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
            ad_cost_krw=0,
            return_cost_krw=0,
            tax_cost_krw=0,
            other_cost_krw=0,
            net_profit_krw=5000,
            status="settled",
            settlement_stage="estimated",
            ad_cost_attribution_status="unattributed",
            is_finalized=False,
        )
        db.add(line)
        db.commit()
        order_id, item_id, line_id = int(order.id), int(item.id), int(line.id)

    source_keys = [f"ad-a-{token}", f"ad-b-{token}"]
    try:
        first = ingest_ad_cost_observation(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            source_key=source_keys[0],
            observation_type="spend",
            amount_krw=1000,
            external_order_id=f"AD-ORDER-{token}",
            external_item_id=f"AD-ITEM-{token}",
            source_type="pytest",
        )
        second = ingest_ad_cost_observation(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            source_key=source_keys[1],
            observation_type="spend",
            amount_krw=500,
            external_order_id=f"AD-ORDER-{token}",
            external_item_id=f"AD-ITEM-{token}",
            source_type="pytest",
        )
        assert first["created"] is True
        assert second["created"] is True

        attributed = attribute_pending_ad_costs(tenant_id=1, limit=100)
        assert attributed["attributed"] >= 2

        with get_db() as db:
            line = db.get(OSSettlementLine, line_id)
            assert line is not None
            assert line.ad_cost_krw == 1500
            assert line.ad_cost_attribution_status == "attributed"

        # Provider correction uses the same source key; it updates rather than duplicates.
        corrected = ingest_ad_cost_observation(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            source_key=source_keys[0],
            observation_type="spend",
            amount_krw=1200,
            external_order_id=f"AD-ORDER-{token}",
            external_item_id=f"AD-ITEM-{token}",
            source_type="pytest-correction",
        )
        assert corrected["created"] is False
        attribute_pending_ad_costs(tenant_id=1, limit=100)

        with get_db() as db:
            line = db.get(OSSettlementLine, line_id)
            assert line is not None
            assert line.ad_cost_krw == 1700
            assert db.query(OSAdCostObservation).filter(
                OSAdCostObservation.source_key.in_(source_keys)
            ).count() == 2
    finally:
        with get_db() as db:
            for row in db.query(OSAdCostObservation).filter(
                OSAdCostObservation.source_key.in_(source_keys)
            ).all():
                db.delete(row)
            db.commit()
        _cleanup_order(order_id)


def test_multi_item_ad_observation_without_item_identity_stays_ambiguous():
    ensure_os_schema()
    token = uuid4().hex
    order_id = 0
    source_key = f"ad-ambiguous-{token}"

    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"AD-MULTI-{token}",
            status="completed",
        )
        db.add(order)
        db.flush()
        for idx in (1, 2):
            db.add(OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"AD-MULTI-ITEM-{idx}-{token}",
                product_name=f"item {idx}",
                quantity=1,
                unit_sale_price_krw=10000,
                status="completed",
            ))
        db.commit()
        order_id = int(order.id)

    try:
        ingest_ad_cost_observation(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            source_key=source_key,
            observation_type="spend",
            amount_krw=900,
            external_order_id=f"AD-MULTI-{token}",
            external_item_id="",
            source_type="pytest",
        )
        result = attribute_pending_ad_costs(tenant_id=1, limit=100)
        assert result["ambiguous"] >= 1

        with get_db() as db:
            row = db.query(OSAdCostObservation).filter_by(source_key=source_key).first()
            assert row is not None
            assert row.attribution_status == "ambiguous"
            assert row.attributed_order_item_id is None
            assert row.settlement_line_id is None
    finally:
        with get_db() as db:
            row = db.query(OSAdCostObservation).filter_by(source_key=source_key).first()
            if row:
                db.delete(row)
            db.commit()
        _cleanup_order(order_id)



def test_provider_correction_moves_ad_cost_without_leaving_old_item_charge():
    ensure_os_schema()
    token = uuid4().hex
    order_ids: list[int] = []
    item_ids: list[int] = []
    line_ids: list[int] = []
    source_key = f"ad-move-{token}"

    with get_db() as db:
        for idx in (1, 2):
            order = OSSalesOrder(
                tenant_id=1,
                platform="coupang",
                account_key="default",
                external_order_id=f"AD-MOVE-ORDER-{idx}-{token}",
                status="completed",
            )
            db.add(order)
            db.flush()
            item = OSSalesOrderItem(
                order_id=int(order.id),
                external_item_id=f"AD-MOVE-ITEM-{idx}-{token}",
                product_name=f"ad move item {idx}",
                quantity=1,
                unit_sale_price_krw=20000,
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
                ad_cost_krw=0,
                return_cost_krw=0,
                tax_cost_krw=0,
                other_cost_krw=0,
                net_profit_krw=5000,
                status="settled",
                settlement_stage="estimated",
                ad_cost_attribution_status="unattributed",
                is_finalized=False,
            )
            db.add(line)
            db.flush()
            order_ids.append(int(order.id))
            item_ids.append(int(item.id))
            line_ids.append(int(line.id))
        db.commit()

    try:
        ingest_ad_cost_observation(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            source_key=source_key,
            observation_type="spend",
            amount_krw=800,
            external_order_id=f"AD-MOVE-ORDER-1-{token}",
            external_item_id=f"AD-MOVE-ITEM-1-{token}",
            source_type="pytest",
        )
        attribute_pending_ad_costs(tenant_id=1, limit=100)

        with get_db() as db:
            assert db.get(OSSettlementLine, line_ids[0]).ad_cost_krw == 800
            assert db.get(OSSettlementLine, line_ids[1]).ad_cost_krw == 0

        ingest_ad_cost_observation(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            source_key=source_key,
            observation_type="spend",
            amount_krw=800,
            external_order_id=f"AD-MOVE-ORDER-2-{token}",
            external_item_id=f"AD-MOVE-ITEM-2-{token}",
            source_type="pytest-correction",
        )
        attribute_pending_ad_costs(tenant_id=1, limit=100)

        with get_db() as db:
            old_line = db.get(OSSettlementLine, line_ids[0])
            new_line = db.get(OSSettlementLine, line_ids[1])
            assert old_line.ad_cost_krw == 0
            assert old_line.ad_cost_attribution_status == "unattributed"
            assert new_line.ad_cost_krw == 800
            assert new_line.ad_cost_attribution_status == "attributed"
    finally:
        with get_db() as db:
            row = db.query(OSAdCostObservation).filter_by(source_key=source_key).first()
            if row:
                db.delete(row)
            for item_id in item_ids:
                for row in db.query(OSSettlementEntry).filter_by(order_item_id=item_id).all():
                    db.delete(row)
                line = db.query(OSSettlementLine).filter_by(order_item_id=item_id).first()
                if line:
                    db.delete(line)
                item = db.get(OSSalesOrderItem, item_id)
                if item:
                    db.delete(item)
            for order_id in order_ids:
                order = db.get(OSSalesOrder, order_id)
                if order:
                    db.delete(order)
            db.commit()
