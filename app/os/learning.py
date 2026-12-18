"""Build auditable LearningSignal facts from confirmed operational outcomes.

Only finalized/confirmed settlement outcomes are learning truth. Estimated P&L is
never promoted into model/recommendation evidence.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.models import (
    OSFulfillment,
    OSLearningSignal,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.schema import ensure_os_schema


def _context(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _upsert_signal(
    db,
    *,
    tenant_id: int,
    item: OSSalesOrderItem,
    line: OSSettlementLine,
    signal_type: str,
    value_int: int,
    extra_context: dict[str, Any] | None = None,
) -> bool:
    context_json = _context({
        "settlement_line_id": int(line.id),
        "order_item_id": int(item.id),
        **(extra_context or {}),
    })
    row = db.query(OSLearningSignal).filter_by(
        tenant_id=int(tenant_id),
        product_id=item.product_id,
        variant_id=item.variant_id,
        listing_id=item.listing_id,
        signal_type=signal_type,
        context_json=context_json,
    ).first()
    observed_at = line.finalized_at or line.settled_at or line.updated_at or datetime.utcnow()
    if row:
        changed = row.value_int != int(value_int) or row.observed_at != observed_at
        row.value_int = int(value_int)
        row.observed_at = observed_at
        return changed
    db.add(OSLearningSignal(
        tenant_id=int(tenant_id),
        product_id=item.product_id,
        variant_id=item.variant_id,
        listing_id=item.listing_id,
        signal_type=signal_type,
        value_int=int(value_int),
        context_json=context_json,
        observed_at=observed_at,
    ))
    return True


def refresh_profit_learning_signals(*, tenant_id: int = 1) -> dict[str, Any]:
    """Translate confirmed settlement outcomes into stable product signals."""
    ensure_os_schema()
    changed = 0
    skipped_unlinked = 0
    skipped_unconfirmed = 0
    processed = 0

    with get_db() as db:
        lines = db.query(OSSettlementLine).filter(
            OSSettlementLine.tenant_id == int(tenant_id)
        ).all()
        for line in lines:
            if not bool(line.is_finalized) or str(line.settlement_stage or "") != "confirmed":
                skipped_unconfirmed += 1
                continue
            item = db.query(OSSalesOrderItem).filter_by(id=line.order_item_id).first()
            if not item or not item.product_id:
                skipped_unlinked += 1
                continue

            fulfillment = db.query(OSFulfillment).filter_by(
                order_item_id=int(item.id)
            ).first()
            revenue = int(line.gross_revenue_krw or 0)
            profit = int(line.net_profit_krw or 0)
            margin_bps = profit * 10_000 // revenue if revenue > 0 else 0
            delay_hours = 0
            supplier_offer_id = int(item.supplier_offer_id or 0)
            if fulfillment:
                supplier_offer_id = int(fulfillment.supplier_offer_id or supplier_offer_id or 0)
                if fulfillment.ordered_at and fulfillment.shipped_at:
                    seconds = max(0, int((fulfillment.shipped_at - fulfillment.ordered_at).total_seconds()))
                    delay_hours = seconds // 3600

            signals = {
                "confirmed_net_profit_krw": profit,
                "confirmed_margin_bps": margin_bps,
                "return_incident": 1 if int(line.return_cost_krw or 0) > 0 else 0,
                "return_cost_krw": int(line.return_cost_krw or 0),
                "shipping_delay_hours": delay_hours,
                "ad_cost_krw": int(line.ad_cost_krw or 0),
            }
            context = {
                "supplier_offer_id": supplier_offer_id or None,
                "fulfillment_mode": str(
                    (fulfillment.fulfillment_mode if fulfillment else None)
                    or item.fulfillment_mode
                    or "dropship"
                ),
                "settlement_stage": "confirmed",
            }
            for signal_type, value in signals.items():
                changed += int(_upsert_signal(
                    db,
                    tenant_id=int(tenant_id),
                    item=item,
                    line=line,
                    signal_type=signal_type,
                    value_int=value,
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
        "skipped_unconfirmed": skipped_unconfirmed,
        "skipped_unlinked": skipped_unlinked,
    }


def learning_profile(*, tenant_id: int, product_id: int) -> dict[str, Any]:
    """Aggregate confirmed LearningSignals into a deterministic product profile."""
    ensure_os_schema()
    with get_db() as db:
        rows = db.query(OSLearningSignal).filter(
            OSLearningSignal.tenant_id == int(tenant_id),
            OSLearningSignal.product_id == int(product_id),
        ).all()

    by_type: dict[str, list[int]] = {}
    for row in rows:
        by_type.setdefault(str(row.signal_type or ""), []).append(int(row.value_int or 0))

    profits = by_type.get("confirmed_net_profit_krw", [])
    margins = by_type.get("confirmed_margin_bps", [])
    returns = by_type.get("return_incident", [])
    delays = by_type.get("shipping_delay_hours", [])
    samples = max(len(profits), len(margins), len(returns), len(delays), 0)

    avg_profit = sum(profits) // len(profits) if profits else 0
    avg_margin = sum(margins) // len(margins) if margins else 0
    return_rate_bps = sum(returns) * 10_000 // len(returns) if returns else 0
    avg_delay = sum(delays) // len(delays) if delays else 0
    positive_profit_rate_bps = (
        sum(1 for value in profits if value > 0) * 10_000 // len(profits)
        if profits else 0
    )

    # Conservative 0-100 deterministic confidence score.
    score = 35
    score += min(25, samples * 5)
    score += (positive_profit_rate_bps - 5_000) * 20 // 10_000 if profits else 0
    score += max(-15, min(15, avg_margin // 200))
    score -= min(20, return_rate_bps // 250)
    score -= min(15, avg_delay // 24)
    score = max(0, min(100, int(score)))

    return {
        "tenant_id": int(tenant_id),
        "product_id": int(product_id),
        "sample_count": samples,
        "avg_confirmed_profit_krw": avg_profit,
        "avg_confirmed_margin_bps": avg_margin,
        "positive_profit_rate_bps": positive_profit_rate_bps,
        "return_rate_bps": return_rate_bps,
        "avg_shipping_delay_hours": avg_delay,
        "confidence_score": score,
        "learning_ready": samples >= 3,
    }


def proposal_confidence(
    *,
    tenant_id: int,
    product_id: int,
    verification_score: int,
    expected_benefit_bps: int = 0,
) -> dict[str, Any]:
    profile = learning_profile(tenant_id=int(tenant_id), product_id=int(product_id))
    verification = max(0, min(100, int(verification_score)))
    learning_score = int(profile["confidence_score"])
    confidence = (learning_score * 70 + verification * 30) // 100
    benefit_bonus = min(20, max(0, int(expected_benefit_bps)) // 100)
    priority = max(0, min(120, confidence + benefit_bonus))
    return {
        **profile,
        "verification_score": verification,
        "proposal_confidence_score": confidence,
        "priority_score": priority,
        "expected_benefit_bps": max(0, int(expected_benefit_bps)),
    }
