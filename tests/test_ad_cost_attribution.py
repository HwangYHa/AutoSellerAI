from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from app.db import get_db
from app.os.ad_attribution import ingest_ad_cost_facts
from app.os.models import (
    OSAdCostFact,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementEntry,
    OSSettlementLine,
)
from app.os.schema import ensure_os_schema


def _graph(platform: str = "coupang"):
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform=platform,
            account_key="default",
            external_order_id=f"AD-ORDER-{token}",
            status="new",
            ordered_at=datetime.utcnow(),
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"AD-ITEM-{token}",
            product_name="ad attribution fixture",
            quantity=1,
            unit_sale_price_krw=20000,
            line_gross_krw=20000,
            status="new",
        )
        db.add(item)
        db.flush()
        line = OSSettlementLine(
            tenant_id=1,
            order_item_id=int(item.id),
            platform=platform,
            status="provisional",
            settlement_stage="estimated",
            ad_cost_attribution_status="unattributed",
            is_finalized=False,
        )
        db.add(line)
        db.commit()
        return {
            "token": token,
            "order_id": int(order.id),
            "external_order_id": str(order.external_order_id),
            "item_id": int(item.id),
            "external_item_id": str(item.external_item_id),
            "line_id": int(line.id),
            "platform": platform,
        }


def _cleanup(graph: dict):
    with get_db() as db:
        db.query(OSSettlementEntry).filter(
            OSSettlementEntry.order_item_id == int(graph["item_id"])
        ).delete(synchronize_session=False)
        db.query(OSAdCostFact).filter(
            OSAdCostFact.tenant_id == 1,
            OSAdCostFact.source_ref.like(f"%{graph['token']}%"),
        ).delete(synchronize_session=False)
        line = db.get(OSSettlementLine, int(graph["line_id"]))
        if line:
            db.delete(line)
        item = db.get(OSSalesOrderItem, int(graph["item_id"]))
        if item:
            db.delete(item)
        order = db.get(OSSalesOrder, int(graph["order_id"]))
        if order:
            db.delete(order)
        db.commit()


def test_exact_ad_fact_matches_order_item_and_updates_settlement():
    graph = _graph()
    try:
        result = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{
                "platform": graph["platform"],
                "source_type": "pytest-report",
                "source_ref": f"row-{graph['token']}",
                "external_order_id": graph["external_order_id"],
                "external_item_id": graph["external_item_id"],
                "attribution_status": "attributed",
                "ad_cost_krw": 1500,
            }],
            reconcile=True,
        )
        assert result["created"] == 1
        assert result["reconcile"]["matched"] == 1

        with get_db() as db:
            fact = db.query(OSAdCostFact).filter_by(
                tenant_id=1,
                source_ref=f"row-{graph['token']}",
            ).one()
            line = db.get(OSSettlementLine, graph["line_id"])
            assert fact.match_status == "matched"
            assert fact.matched_order_item_id == graph["item_id"]
            assert fact.matched_settlement_line_id == graph["line_id"]
            assert line.ad_cost_krw == 1500
            assert line.ad_cost_attribution_status == "attributed"
            assert line.settlement_stage == "estimated"
            assert line.is_finalized is False
    finally:
        _cleanup(graph)


def test_ad_fact_reimport_is_idempotent_and_amount_correction_is_delta():
    graph = _graph()
    source_ref = f"correction-{graph['token']}"
    base = {
        "platform": graph["platform"],
        "source_type": "pytest-report",
        "source_ref": source_ref,
        "external_order_id": graph["external_order_id"],
        "external_item_id": graph["external_item_id"],
        "attribution_status": "attributed",
    }
    try:
        first = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{**base, "ad_cost_krw": 1500}],
            reconcile=True,
        )
        assert first["created"] == 1

        correction = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{**base, "ad_cost_krw": 2000}],
            reconcile=True,
        )
        assert correction["created"] == 0
        assert correction["updated"] == 1

        same_again = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{**base, "ad_cost_krw": 2000}],
            reconcile=True,
        )
        assert same_again["created"] == 0
        assert same_again["updated"] == 0

        with get_db() as db:
            facts = db.query(OSAdCostFact).filter_by(
                tenant_id=1,
                source_ref=source_ref,
            ).all()
            line = db.get(OSSettlementLine, graph["line_id"])
            ad_entries = db.query(OSSettlementEntry).filter(
                OSSettlementEntry.order_item_id == graph["item_id"],
                OSSettlementEntry.entry_type == "ad_cost",
            ).order_by(OSSettlementEntry.id.asc()).all()
            assert len(facts) == 1
            assert line.ad_cost_krw == 2000
            assert sum(int(row.amount_krw) for row in ad_entries) == -2000
            assert len(ad_entries) == 2
    finally:
        _cleanup(graph)


def test_explicit_not_run_zero_is_preserved():
    graph = _graph("smartstore")
    try:
        result = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{
                "platform": graph["platform"],
                "source_type": "pytest-report",
                "source_ref": f"not-run-{graph['token']}",
                "external_order_id": graph["external_order_id"],
                "external_item_id": graph["external_item_id"],
                "attribution_status": "not_run",
                "ad_cost_krw": 0,
            }],
            reconcile=True,
        )
        assert result["reconcile"]["matched"] == 1
        with get_db() as db:
            line = db.get(OSSettlementLine, graph["line_id"])
            assert line.ad_cost_krw == 0
            assert line.ad_cost_attribution_status == "not_run"
    finally:
        _cleanup(graph)


def test_product_only_ad_fact_is_not_guessed_onto_order_item():
    graph = _graph()
    try:
        result = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{
                "platform": graph["platform"],
                "source_type": "pytest-campaign-report",
                "source_ref": f"product-only-{graph['token']}",
                "external_product_id": "PRODUCT-ONLY-NO-ORDER",
                "attribution_status": "unattributed",
                "ad_cost_krw": 3300,
            }],
            reconcile=True,
        )
        assert result["reconcile"]["unmatched"] == 1
        with get_db() as db:
            fact = db.query(OSAdCostFact).filter_by(
                tenant_id=1,
                source_ref=f"product-only-{graph['token']}",
            ).one()
            line = db.get(OSSettlementLine, graph["line_id"])
            assert fact.match_status == "unmatched"
            assert fact.matched_order_item_id is None
            assert line.ad_cost_krw == 0
            assert line.ad_cost_attribution_status == "unattributed"
    finally:
        _cleanup(graph)


def test_corrected_ad_identity_recalculates_old_and_new_order_items():
    left = _graph()
    right = _graph()
    source_ref = f"move-{left['token']}"
    try:
        ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{
                "platform": left["platform"],
                "source_type": "pytest-report",
                "source_ref": source_ref,
                "external_order_id": left["external_order_id"],
                "external_item_id": left["external_item_id"],
                "attribution_status": "attributed",
                "ad_cost_krw": 2500,
            }],
            reconcile=True,
        )
        with get_db() as db:
            assert db.get(OSSettlementLine, left["line_id"]).ad_cost_krw == 2500

        moved = ingest_ad_cost_facts(
            tenant_id=1,
            facts=[{
                "platform": right["platform"],
                "source_type": "pytest-report",
                "source_ref": source_ref,
                "external_order_id": right["external_order_id"],
                "external_item_id": right["external_item_id"],
                "attribution_status": "attributed",
                "ad_cost_krw": 2500,
            }],
            reconcile=True,
        )
        assert moved["updated"] == 1

        with get_db() as db:
            fact = db.query(OSAdCostFact).filter_by(
                tenant_id=1,
                source_ref=source_ref,
            ).one()
            old_line = db.get(OSSettlementLine, left["line_id"])
            new_line = db.get(OSSettlementLine, right["line_id"])
            assert fact.matched_order_item_id == right["item_id"]
            assert old_line.ad_cost_krw == 0
            assert old_line.ad_cost_attribution_status == "unattributed"
            assert new_line.ad_cost_krw == 2500
            assert new_line.ad_cost_attribution_status == "attributed"
    finally:
        _cleanup(left)
        _cleanup(right)
