"""Confirmed operational outcomes -> auditable LearningSignal feedback.

Learning never consumes estimated profit. Only finalized/confirmed settlement
lines can influence supplier selection or sourcing recommendations.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db import get_db
from app.os.models import (
    OSFulfillment,
    OSLearningSignal,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplierOffer,
)
from app.os.schema import ensure_os_schema


def _context(data: dict[str, Any]) -> str:
    return json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def _hours_between(start: datetime | None, end: datetime | None) -> int | None:
    if start is None or end is None or end < start:
        return None
    seconds = int((end - start).total_seconds())
    return max(0, (seconds + 3599) // 3600)


def _upsert_signal(
    db: Session,
    *,
    tenant_id: int,
    item: OSSalesOrderItem,
    line: OSSettlementLine,
    supplier_id: int | None,
    supplier_offer_id: int | None,
    signal_type: str,
    value_int: int,
    observed_at: datetime,
    extra_context: dict[str, Any] | None = None,
) -> bool:
    signal_key = f"settlement-{int(tenant_id)}-{int(line.id)}-{signal_type}"
    context_json = _context({
        "settlement_line_id": int(line.id),
        "order_item_id": int(item.id),
        "supplier_offer_id": supplier_offer_id,
        **(extra_context or {}),
    })
    row = db.query(OSLearningSignal).filter_by(signal_key=signal_key).first()
    if row:
        changed = any((
            row.value_int != int(value_int),
            row.product_id != item.product_id,
            row.variant_id != item.variant_id,
            row.listing_id != item.listing_id,
            row.supplier_id != supplier_id,
            row.supplier_offer_id != supplier_offer_id,
            row.context_json != context_json,
            row.observed_at != observed_at,
        ))
        row.product_id = item.product_id
        row.variant_id = item.variant_id
        row.listing_id = item.listing_id
        row.supplier_id = supplier_id
        row.supplier_offer_id = supplier_offer_id
        row.value_int = int(value_int)
        row.context_json = context_json
        row.observed_at = observed_at
        return changed

    db.add(OSLearningSignal(
        tenant_id=int(tenant_id),
        product_id=item.product_id,
        variant_id=item.variant_id,
        listing_id=item.listing_id,
        supplier_id=supplier_id,
        supplier_offer_id=supplier_offer_id,
        signal_key=signal_key,
        signal_type=signal_type,
        value_int=int(value_int),
        context_json=context_json,
        observed_at=observed_at,
    ))
    return True


def refresh_profit_learning_signals(*, tenant_id: int = 1) -> dict[str, Any]:
    """Build feedback only from Truth-Gate-confirmed settlement lines."""
    ensure_os_schema()
    changed = 0
    skipped_unlinked = 0
    skipped_unfinalized = 0
    processed = 0

    with get_db() as db:
        lines = (
            db.query(OSSettlementLine)
            .filter(OSSettlementLine.tenant_id == int(tenant_id))
            .order_by(OSSettlementLine.id.asc())
            .all()
        )
        for line in lines:
            if not bool(line.is_finalized) or str(line.settlement_stage or "") != "confirmed":
                skipped_unfinalized += 1
                continue

            item = db.get(OSSalesOrderItem, int(line.order_item_id))
            if not item or not item.product_id:
                skipped_unlinked += 1
                continue

            fulfillment = (
                db.query(OSFulfillment)
                .filter_by(order_item_id=int(item.id))
                .first()
            )
            offer_id = int(
                (fulfillment.supplier_offer_id if fulfillment else None)
                or item.supplier_offer_id
                or 0
            )
            offer = db.get(OSSupplierOffer, offer_id) if offer_id else None
            supplier_id = int(offer.supplier_id) if offer else None
            supplier_offer_id = int(offer.id) if offer else None

            order = db.get(OSSalesOrder, int(item.order_id))
            revenue = max(0, int(line.gross_revenue_krw or 0))
            profit = int(line.net_profit_krw or 0)
            margin_bps = (
                (profit * 10_000) // revenue
                if revenue > 0
                else 0
            )
            return_flag = 1 if int(line.return_cost_krw or 0) > 0 else 0
            observed_at = (
                line.finalized_at
                or line.settled_at
                or line.updated_at
                or datetime.utcnow()
            )

            base_context = {
                "fulfillment_id": int(fulfillment.id) if fulfillment else None,
                "order_id": int(order.id) if order else None,
                "platform": str(order.platform or line.platform or "") if order else str(line.platform or ""),
                "confirmed": True,
            }
            signals: list[tuple[str, int, dict[str, Any]]] = [
                ("confirmed_net_profit_krw", profit, base_context),
                ("confirmed_margin_bps", margin_bps, base_context),
                ("return_flag", return_flag, base_context),
                ("return_cost_krw", int(line.return_cost_krw or 0), base_context),
            ]

            if fulfillment:
                ship_hours = _hours_between(fulfillment.ordered_at, fulfillment.shipped_at)
                if ship_hours is not None:
                    signals.append((
                        "supplier_ship_hours",
                        ship_hours,
                        {
                            **base_context,
                            "supplier_ordered_at": fulfillment.ordered_at,
                            "supplier_shipped_at": fulfillment.shipped_at,
                        },
                    ))
                    if offer and int(offer.lead_time_days or 0) > 0:
                        expected_hours = int(offer.lead_time_days) * 24
                        signals.append((
                            "supplier_delay_hours",
                            max(0, ship_hours - expected_hours),
                            {
                                **base_context,
                                "expected_lead_time_days": int(offer.lead_time_days),
                            },
                        ))

            for signal_type, value, context in signals:
                changed += int(_upsert_signal(
                    db,
                    tenant_id=int(tenant_id),
                    item=item,
                    line=line,
                    supplier_id=supplier_id,
                    supplier_offer_id=supplier_offer_id,
                    signal_type=signal_type,
                    value_int=int(value),
                    observed_at=observed_at,
                    extra_context=context,
                ))
            processed += 1

        db.commit()

    return {
        "ok": True,
        "tenant_id": int(tenant_id),
        "settlement_lines": len(lines),
        "confirmed_lines_processed": processed,
        "signals_changed": changed,
        "skipped_unfinalized": skipped_unfinalized,
        "skipped_unlinked": skipped_unlinked,
    }


def supplier_offer_learning_score(
    db: Session,
    offer_id: int,
    *,
    min_samples: int = 3,
) -> dict[str, Any]:
    """Return a conservative score for supplier-offer tie breaking."""
    rows = (
        db.query(OSLearningSignal)
        .filter(
            OSLearningSignal.supplier_offer_id == int(offer_id),
            OSLearningSignal.signal_type.in_([
                "confirmed_margin_bps",
                "confirmed_net_profit_krw",
                "return_flag",
                "supplier_delay_hours",
            ]),
        )
        .all()
    )
    by_type: dict[str, list[int]] = {}
    for row in rows:
        by_type.setdefault(str(row.signal_type), []).append(int(row.value_int or 0))

    margins = by_type.get("confirmed_margin_bps", [])
    samples = len(margins)
    returns = by_type.get("return_flag", [])
    delays = by_type.get("supplier_delay_hours", [])
    profits = by_type.get("confirmed_net_profit_krw", [])

    avg_margin_bps = sum(margins) // samples if samples else 0
    return_rate_bps = (
        (sum(returns) * 10_000) // len(returns)
        if returns else 0
    )
    avg_delay_hours = sum(delays) // len(delays) if delays else 0
    avg_profit_krw = sum(profits) // len(profits) if profits else 0

    # Margin is the positive signal. Returns are heavily penalized; supplier
    # delay is a smaller operational penalty. All values are deterministic ints.
    score = (
        avg_margin_bps
        - (2 * return_rate_bps)
        - (min(max(0, avg_delay_hours), 720) * 5)
    )
    return {
        "offer_id": int(offer_id),
        "samples": samples,
        "eligible": samples >= max(1, int(min_samples)),
        "avg_margin_bps": avg_margin_bps,
        "return_rate_bps": return_rate_bps,
        "avg_delay_hours": avg_delay_hours,
        "avg_profit_krw": avg_profit_krw,
        "score": score,
    }


def learning_feedback_summary(
    *,
    tenant_id: int = 1,
    min_samples: int = 3,
    limit: int = 100,
) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        offer_ids = [
            int(value)
            for (value,) in (
                db.query(OSLearningSignal.supplier_offer_id)
                .filter(
                    OSLearningSignal.tenant_id == int(tenant_id),
                    OSLearningSignal.supplier_offer_id.isnot(None),
                    OSLearningSignal.signal_type == "confirmed_margin_bps",
                )
                .distinct()
                .limit(max(1, min(int(limit), 1000)))
                .all()
            )
            if value is not None
        ]
        items = [supplier_offer_learning_score(db, offer_id, min_samples=min_samples) for offer_id in offer_ids]
        items.sort(key=lambda row: (-int(row["score"]), -int(row["samples"]), int(row["offer_id"])))

        signal_count = int(
            db.query(OSLearningSignal)
            .filter(OSLearningSignal.tenant_id == int(tenant_id))
            .count()
        )

    return {
        "ok": True,
        "tenant_id": int(tenant_id),
        "signal_count": signal_count,
        "offer_count": len(items),
        "eligible_offer_count": sum(1 for row in items if row["eligible"]),
        "min_samples": max(1, int(min_samples)),
        "items": items,
    }
