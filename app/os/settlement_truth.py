"""Settlement truth helpers for MercantOS.

The mutable OSSettlementLine is an operational summary. OSSettlementEntry is the
append-only accounting journal. Money stays integer KRW and final profit is
claimed only when all required facts are confirmed.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.os.models import (
    OSFulfillment,
    OSSettlementEntry,
    OSSettlementLine,
    OSSalesOrderItem,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.commerce_automation_models import OSChannelSettlement
from app.os.cost_integrity import AMOUNT_MISMATCH_CODE


_COST_ENTRY_TYPES = {
    "supply_cost": "supply_cost_krw",
    "platform_fee": "platform_fee_krw",
    "supplier_shipping": "shipping_cost_krw",
    "ad_cost": "ad_cost_krw",
    "return_cost": "return_cost_krw",
    "tax_cost": "tax_cost_krw",
    "other_cost": "other_cost_krw",
}


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def append_settlement_entry(
    db: Session,
    *,
    tenant_id: int,
    order_item_id: int,
    entry_key: str,
    entry_type: str,
    amount_krw: int,
    settlement_line_id: int | None = None,
    fulfillment_id: int | None = None,
    source_type: str = "",
    source_ref: str = "",
    is_confirmed: bool = False,
    metadata: dict[str, Any] | None = None,
    observed_at: datetime | None = None,
) -> OSSettlementEntry:
    """Append one idempotent ledger fact.

    Revenue/credits are positive. Costs/debits are negative.
    """
    key = str(entry_key or "").strip()
    if not key:
        raise ValueError("settlement entry_key is required")
    kind = str(entry_type or "").strip()
    if kind != "sale" and kind not in _COST_ENTRY_TYPES:
        raise ValueError(f"unsupported settlement entry_type: {kind}")

    existing = db.query(OSSettlementEntry).filter_by(entry_key=key).first()
    if existing is not None:
        return existing

    amount = int(amount_krw)
    # Individual delta entries may reverse a prior fact, so their sign can be
    # opposite to the category's normal direction. The summary target remains
    # revenue-positive / cost-negative and is enforced by sync_settlement_total.
    row = OSSettlementEntry(
        tenant_id=int(tenant_id),
        order_item_id=int(order_item_id),
        settlement_line_id=int(settlement_line_id) if settlement_line_id else None,
        fulfillment_id=int(fulfillment_id) if fulfillment_id else None,
        entry_key=key,
        entry_type=kind,
        amount_krw=amount,
        source_type=str(source_type or "")[:60],
        source_ref=str(source_ref or "")[:240],
        is_confirmed=bool(is_confirmed),
        metadata_json=_dumps(metadata or {}),
        observed_at=observed_at or datetime.utcnow(),
    )
    db.add(row)
    db.flush()
    return row




def ensure_settlement_ledger_seeded(
    db: Session,
    line: OSSettlementLine,
) -> int:
    """Seed a pre-ledger summary once when no journal facts exist yet.

    Production migrations already backfill these rows. This guard covers fresh
    databases, tests, and rolling deployments where an old writer may create a
    summary immediately before the ledger-aware service handles it.
    """
    count = int(
        db.query(func.count(OSSettlementEntry.id))
        .filter(
            OSSettlementEntry.tenant_id == int(line.tenant_id),
            OSSettlementEntry.order_item_id == int(line.order_item_id),
        )
        .scalar()
        or 0
    )
    if count:
        return 0

    values = (
        ("sale", int(line.gross_revenue_krw or 0)),
        ("supply_cost", -int(line.supply_cost_krw or 0)),
        ("platform_fee", -int(line.platform_fee_krw or 0)),
        ("supplier_shipping", -int(line.shipping_cost_krw or 0)),
        ("ad_cost", -int(line.ad_cost_krw or 0)),
        ("return_cost", -int(line.return_cost_krw or 0)),
        ("tax_cost", -int(line.tax_cost_krw or 0)),
        ("other_cost", -int(line.other_cost_krw or 0)),
    )
    seeded = 0
    for entry_type, amount in values:
        if amount == 0:
            continue
        append_settlement_entry(
            db,
            tenant_id=int(line.tenant_id),
            order_item_id=int(line.order_item_id),
            settlement_line_id=int(line.id),
            fulfillment_id=int(line.fulfillment_id) if line.fulfillment_id else None,
            entry_key=f"runtime-bootstrap:{line.id}:{entry_type}",
            entry_type=entry_type,
            amount_krw=amount,
            source_type="summary_bootstrap",
            source_ref=str(line.id),
            is_confirmed=False,
            observed_at=line.updated_at or line.created_at or datetime.utcnow(),
        )
        seeded += 1
    return seeded

def sync_settlement_total(
    db: Session,
    *,
    tenant_id: int,
    order_item_id: int,
    settlement_line_id: int,
    entry_type: str,
    target_amount_krw: int,
    source_type: str,
    source_ref: str,
    fulfillment_id: int | None = None,
    is_confirmed: bool = False,
    metadata: dict[str, Any] | None = None,
    observed_at: datetime | None = None,
) -> OSSettlementEntry | None:
    """Append only the delta required to make one entry type equal target truth.

    The current total includes legacy-backfilled entries, so authoritative facts
    replace legacy snapshots without deleting or mutating accounting history.
    """
    line = db.get(OSSettlementLine, int(settlement_line_id))
    if line is not None:
        ensure_settlement_ledger_seeded(db, line)

    current = int(
        db.query(func.coalesce(func.sum(OSSettlementEntry.amount_krw), 0))
        .filter(
            OSSettlementEntry.tenant_id == int(tenant_id),
            OSSettlementEntry.order_item_id == int(order_item_id),
            OSSettlementEntry.entry_type == str(entry_type),
        )
        .scalar()
        or 0
    )
    target = int(target_amount_krw)
    if entry_type == "sale" and target < 0:
        raise ValueError("sale target must be non-negative")
    if entry_type in _COST_ENTRY_TYPES and target > 0:
        raise ValueError("cost target must be zero or negative")
    delta = target - current
    if delta == 0:
        return None

    key = (
        f"sync:{source_type}:{source_ref}:{entry_type}:"
        f"{current}:{target}"
    )
    return append_settlement_entry(
        db,
        tenant_id=tenant_id,
        order_item_id=order_item_id,
        settlement_line_id=settlement_line_id,
        fulfillment_id=fulfillment_id,
        entry_key=key,
        entry_type=entry_type,
        amount_krw=delta,
        source_type=source_type,
        source_ref=source_ref,
        is_confirmed=is_confirmed,
        metadata=metadata,
        observed_at=observed_at,
    )

def recompute_settlement_summary(db: Session, line: OSSettlementLine) -> OSSettlementLine:
    """Recompute a summary exclusively from its append-only ledger entries."""
    rows = db.query(
        OSSettlementEntry.entry_type,
        func.coalesce(func.sum(OSSettlementEntry.amount_krw), 0),
    ).filter(
        OSSettlementEntry.tenant_id == int(line.tenant_id),
        OSSettlementEntry.order_item_id == int(line.order_item_id),
    ).group_by(OSSettlementEntry.entry_type).all()

    totals = {str(kind): int(amount or 0) for kind, amount in rows}
    line.gross_revenue_krw = max(0, totals.get("sale", 0))
    for entry_type, attr in _COST_ENTRY_TYPES.items():
        setattr(line, attr, max(0, -totals.get(entry_type, 0)))
    line.net_profit_krw = sum(totals.values())
    db.add(line)
    db.flush()
    return line


def finalization_blockers(db: Session, line: OSSettlementLine) -> list[str]:
    """Return exact reasons why a P&L summary cannot be called confirmed."""
    blockers: list[str] = []
    item = db.get(OSSalesOrderItem, int(line.order_item_id))
    fulfillment = (
        db.query(OSFulfillment).filter_by(order_item_id=int(line.order_item_id)).first()
        if item else None
    )
    if not fulfillment or str(fulfillment.status or "") != "completed":
        blockers.append("fulfillment_not_completed")
    if fulfillment and str(fulfillment.failure_code or "") == AMOUNT_MISMATCH_CODE:
        blockers.append("supplier_amount_mismatch")
    if fulfillment and str(fulfillment.failure_code or "") == "INTERNAL_INVENTORY_COMMIT_MISMATCH":
        blockers.append("internal_inventory_mismatch")

    fulfillment_mode = str(
        (fulfillment.fulfillment_mode if fulfillment else None)
        or (item.fulfillment_mode if item else None)
        or "dropship"
    ).lower()

    if fulfillment_mode == "dropship":
        offer_id = int(
            (fulfillment.supplier_offer_id if fulfillment else None)
            or (item.supplier_offer_id if item else None)
            or 0
        )
        verification = (
            db.query(OSOfferVerification).filter_by(offer_id=offer_id).first()
            if offer_id else None
        )
        offer = db.get(OSSupplierOffer, offer_id) if offer_id else None
        if not verification or str(verification.verification_status or "") != "verified":
            blockers.append("supplier_verification_not_verified")
        if not verification or not verification.price_known or not offer or offer.supply_price_krw is None:
            blockers.append("supply_cost_unconfirmed")
        if not verification or not verification.shipping_fee_known or not offer or offer.shipping_fee_krw is None:
            blockers.append("supplier_shipping_unconfirmed")
    else:
        if not fulfillment or not bool(fulfillment.supply_cost_known):
            blockers.append("supply_cost_unconfirmed")
        if not fulfillment or not bool(fulfillment.shipping_cost_known):
            blockers.append("shipping_cost_unconfirmed")

    channel = None
    if item:
        from app.os.models import OSSalesOrder
        order = db.get(OSSalesOrder, int(item.order_id))
        if order:
            channel = db.query(OSChannelSettlement).filter(
                OSChannelSettlement.platform == str(order.platform or line.platform or ""),
                OSChannelSettlement.external_order_id == str(order.external_order_id or ""),
                OSChannelSettlement.external_item_id == str(item.external_item_id or ""),
            ).order_by(OSChannelSettlement.id.desc()).first()
            if channel is None:
                rows = db.query(OSChannelSettlement).filter(
                    OSChannelSettlement.platform == str(order.platform or line.platform or ""),
                    OSChannelSettlement.external_order_id == str(order.external_order_id or ""),
                ).all()
                if len(rows) == 1:
                    channel = rows[0]
    if channel is None or not str(channel.settlement_date or ""):
        blockers.append("channel_settlement_unconfirmed")

    if str(line.ad_cost_attribution_status or "") not in {"not_run", "attributed"}:
        blockers.append("ad_cost_unattributed")

    return blockers



def apply_ad_cost_attribution(
    db: Session,
    line: OSSettlementLine,
    *,
    status: str,
    ad_cost_krw: int = 0,
    source_ref: str,
    observed_at: datetime | None = None,
) -> OSSettlementLine:
    """Apply an explicit ad-spend fact and re-evaluate finalization.

    not_run is an affirmative zero-spend fact. unattributed is uncertainty and
    cannot finalize profit. attributed may be zero or positive when a source
    explicitly completed attribution for the order item.
    """
    normalized = str(status or "").strip().lower()
    if normalized not in {"not_run", "unattributed", "attributed"}:
        raise ValueError(f"unsupported ad attribution status: {status}")

    amount = int(ad_cost_krw)
    if amount < 0:
        raise ValueError("ad_cost_krw must be non-negative")
    if normalized == "not_run" and amount != 0:
        raise ValueError("not_run requires ad_cost_krw=0")
    if not str(source_ref or "").strip():
        raise ValueError("source_ref is required for ad attribution")

    if normalized in {"not_run", "attributed"}:
        sync_settlement_total(
            db,
            tenant_id=int(line.tenant_id),
            order_item_id=int(line.order_item_id),
            settlement_line_id=int(line.id),
            fulfillment_id=int(line.fulfillment_id) if line.fulfillment_id else None,
            entry_type="ad_cost",
            target_amount_krw=-amount,
            source_type="ad_attribution",
            source_ref=str(source_ref),
            is_confirmed=True,
            observed_at=observed_at,
            metadata={"attribution_status": normalized},
        )
        recompute_settlement_summary(db, line)

    line.ad_cost_attribution_status = normalized
    if normalized == "unattributed":
        line.settlement_stage = "estimated"
        line.is_finalized = False
        line.finalized_at = None
    else:
        try_finalize_settlement(db, line)
    db.add(line)
    db.flush()
    return line

def try_finalize_settlement(db: Session, line: OSSettlementLine, *, now: datetime | None = None) -> bool:
    blockers = finalization_blockers(db, line)
    if blockers:
        line.settlement_stage = "estimated"
        line.is_finalized = False
        line.finalized_at = None
        db.add(line)
        return False

    line.settlement_stage = "confirmed"
    line.is_finalized = True
    line.finalized_at = now or datetime.utcnow()
    db.add(line)
    return True
