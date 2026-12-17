"""Canonical integer-KRW settlement rules for MercantOS.

Estimated financial facts may be incomplete. Confirmation is intentionally a
separate state transition and is refused until fulfillment, marketplace fees,
supplier costs and advertising attribution are all resolved.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from app.os.models import OSFulfillment, OSSettlementLine
from app.os.state import SETTLEMENT_STATES, transition_status


class SettlementFinalizationError(ValueError):
    pass


def _krw(value: int | None) -> int:
    if value is None:
        raise SettlementFinalizationError("확정 손익 계산에 필요한 금액이 아직 미확인(NULL)입니다.")
    return int(value)


def compute_net_profit_krw(
    *,
    gross_sales_krw: int,
    supply_cost_krw: int,
    platform_fee_krw: int,
    supplier_shipping_krw: int,
    ad_cost_krw: int,
    return_cost_krw: int,
    tax_cost_krw: int,
    other_cost_krw: int,
) -> int:
    """Compute profit using integer KRW only."""
    return (
        int(gross_sales_krw)
        - int(supply_cost_krw)
        - int(platform_fee_krw)
        - int(supplier_shipping_krw)
        - int(ad_cost_krw)
        - int(return_cost_krw)
        - int(tax_cost_krw)
        - int(other_cost_krw)
    )


def settlement_finalization_blockers(
    line: OSSettlementLine,
    fulfillment: OSFulfillment | None,
    *,
    claim_settlement_complete: bool = False,
) -> list[str]:
    blockers: list[str] = []

    if not claim_settlement_complete:
        if fulfillment is None:
            blockers.append("FULFILLMENT_MISSING")
        elif str(fulfillment.status or "") != "completed":
            blockers.append("FULFILLMENT_NOT_COMPLETED")

    required = {
        "gross_sales_krw": line.gross_sales_krw,
        "supply_cost_krw": line.supply_cost_krw,
        "platform_fee_krw": line.platform_fee_krw,
        "supplier_shipping_krw": line.supplier_shipping_krw,
    }
    for name, value in required.items():
        if value is None:
            blockers.append(f"{name.upper()}_UNKNOWN")

    if str(line.ad_cost_attribution_status or "unattributed") == "unattributed":
        blockers.append("AD_COST_UNATTRIBUTED")
    elif str(line.ad_cost_attribution_status or "") not in {"not_run", "attributed"}:
        blockers.append("AD_COST_ATTRIBUTION_INVALID")

    return blockers


def recalculate_settlement(line: OSSettlementLine) -> int | None:
    """Recalculate canonical profit if every mandatory component is known."""
    try:
        value = compute_net_profit_krw(
            gross_sales_krw=_krw(line.gross_sales_krw),
            supply_cost_krw=_krw(line.supply_cost_krw),
            platform_fee_krw=_krw(line.platform_fee_krw),
            supplier_shipping_krw=_krw(line.supplier_shipping_krw),
            ad_cost_krw=int(line.ad_cost_krw or 0),
            return_cost_krw=int(line.return_cost_krw or 0),
            tax_cost_krw=int(line.tax_cost_krw or 0),
            other_cost_krw=int(line.other_cost_krw or 0),
        )
    except SettlementFinalizationError:
        line.net_profit_krw = None
        return None

    line.net_profit_krw = int(value)
    return int(value)


def sync_legacy_settlement_columns(line: OSSettlementLine) -> None:
    """Dual-write old read-model columns during expand-contract migration."""
    line.gross_revenue_krw = int(line.gross_sales_krw or 0)
    line.shipping_cost_krw = int(line.supplier_shipping_krw or 0)
    line.status = "settled" if line.settlement_stage == "confirmed" else "provisional"
    line.settled_at = line.finalized_at if line.is_finalized else None


def confirm_settlement(
    db,
    line: OSSettlementLine,
    fulfillment: OSFulfillment | None,
    *,
    actor: str = "settlement-worker",
    claim_settlement_complete: bool = False,
) -> OSSettlementLine:
    """Atomically confirm a settlement line after every evidence gate passes."""
    blockers = settlement_finalization_blockers(
        line,
        fulfillment,
        claim_settlement_complete=claim_settlement_complete,
    )
    if blockers:
        raise SettlementFinalizationError(
            "정산 확정 조건이 충족되지 않았습니다: " + ", ".join(blockers)
        )

    recalculate_settlement(line)
    if line.net_profit_krw is None:
        raise SettlementFinalizationError("확정 순이익을 계산할 수 없습니다.")

    transition_status(
        db,
        line,
        SETTLEMENT_STATES,
        "confirmed",
        entity_type="settlement",
        actor=actor,
        reason="all settlement evidence gates satisfied",
        metadata={
            "order_item_id": int(line.order_item_id),
            "fulfillment_id": int(line.fulfillment_id) if line.fulfillment_id else None,
            "ad_cost_attribution_status": str(line.ad_cost_attribution_status),
        },
        status_attr="settlement_stage",
    )
    line.is_finalized = True
    line.finalized_at = datetime.now(timezone.utc)
    sync_legacy_settlement_columns(line)
    return line
