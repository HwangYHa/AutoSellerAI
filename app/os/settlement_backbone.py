"""Settlement truth gate for MercantOS."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.db import get_db
from app.os.commerce_automation_models import OSChannelSettlement
from app.os.models import OSFulfillment, OSSalesOrder, OSSalesOrderItem, OSSettlementLine
from app.os.schema import ensure_os_schema
from app.os.state import SETTLEMENT_STAGES

AD_ATTRIBUTION_STATES = {"not_run", "unattributed", "attributed"}


def _money(value: int | None) -> int:
    return int(value or 0)


def calculate_net_profit_krw(line: OSSettlementLine) -> int:
    return (
        _money(line.gross_revenue_krw)
        - _money(line.supply_cost_krw)
        - _money(line.platform_fee_krw)
        - _money(line.shipping_cost_krw)
        - _money(line.ad_cost_krw)
        - _money(line.return_cost_krw)
        - _money(line.tax_cost_krw)
        - _money(line.other_cost_krw)
    )


def _channel_settlement_for_item(
    db: Session,
    *,
    line: OSSettlementLine,
    item: OSSalesOrderItem,
    order: OSSalesOrder,
) -> OSChannelSettlement | None:
    query = db.query(OSChannelSettlement).filter(
        OSChannelSettlement.platform == str(line.platform or order.platform or ""),
        OSChannelSettlement.external_order_id == str(order.external_order_id or ""),
    )
    external_item_id = str(item.external_item_id or "")
    if external_item_id:
        exact = query.filter(OSChannelSettlement.external_item_id == external_item_id).first()
        if exact is not None:
            return exact
    rows = query.limit(2).all()
    return rows[0] if len(rows) == 1 else None


def settlement_confirmation_blockers(
    db: Session,
    line: OSSettlementLine,
) -> list[str]:
    blockers: list[str] = []
    item = db.get(OSSalesOrderItem, int(line.order_item_id))
    if item is None:
        return ["order_item_missing"]

    order = db.get(OSSalesOrder, int(item.order_id))
    if order is None:
        blockers.append("sales_order_missing")

    fulfillment = (
        db.get(OSFulfillment, int(line.fulfillment_id))
        if line.fulfillment_id
        else db.query(OSFulfillment).filter_by(order_item_id=int(item.id)).first()
    )
    if fulfillment is None:
        blockers.append("fulfillment_missing")
    else:
        if not line.fulfillment_id:
            line.fulfillment_id = int(fulfillment.id)
        if str(fulfillment.status or "") != "completed":
            blockers.append("fulfillment_not_completed")

    if line.supply_cost_krw is None:
        blockers.append("supply_cost_unknown")
    if line.shipping_cost_krw is None:
        blockers.append("supplier_shipping_unknown")
    if line.gross_revenue_krw is None:
        blockers.append("gross_sales_unknown")
    if line.platform_fee_krw is None:
        blockers.append("platform_fee_unknown")

    if order is not None:
        channel = _channel_settlement_for_item(db, line=line, item=item, order=order)
        if channel is None:
            blockers.append("channel_settlement_missing")
        elif not str(channel.settlement_date or "").strip():
            blockers.append("channel_settlement_not_confirmed")
        else:
            if int(channel.gross_revenue_krw or 0) != int(line.gross_revenue_krw or 0):
                blockers.append("gross_sales_mismatch")
            if int(channel.platform_fee_krw or 0) != int(line.platform_fee_krw or 0):
                blockers.append("platform_fee_mismatch")

    ad_status = str(line.ad_cost_attribution_status or "unattributed").lower()
    if ad_status not in AD_ATTRIBUTION_STATES:
        blockers.append("ad_attribution_invalid")
    elif ad_status == "unattributed":
        blockers.append("ad_cost_unattributed")
    elif ad_status == "not_run" and _money(line.ad_cost_krw) != 0:
        blockers.append("ad_not_run_but_cost_nonzero")

    if int(line.net_profit_krw or 0) != calculate_net_profit_krw(line):
        blockers.append("net_profit_mismatch")

    return blockers


def finalize_settlement_line(
    settlement_line_id: int,
    *,
    actor: str = "system",
) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        line = db.get(OSSettlementLine, int(settlement_line_id))
        if line is None:
            return {"ok": False, "error": "정산 원장을 찾을 수 없습니다."}

        if line.is_finalized and line.settlement_stage == "confirmed":
            return {
                "ok": True,
                "reused": True,
                "settlement_line_id": int(line.id),
                "net_profit_krw": int(line.net_profit_krw or 0),
            }

        blockers = settlement_confirmation_blockers(db, line)
        if blockers:
            db.rollback()
            return {
                "ok": False,
                "settlement_line_id": int(line.id),
                "blockers": blockers,
                "error": "확정 순이익 조건이 충족되지 않았습니다.",
            }

        SETTLEMENT_STAGES.require(str(line.settlement_stage or "estimated"), "confirmed")
        line.net_profit_krw = calculate_net_profit_krw(line)
        line.settlement_stage = "confirmed"
        line.is_finalized = True
        line.finalized_at = datetime.utcnow()
        line.status = "settled"
        if line.settled_at is None:
            line.settled_at = line.finalized_at
        db.commit()

        return {
            "ok": True,
            "reused": False,
            "settlement_line_id": int(line.id),
            "settlement_stage": line.settlement_stage,
            "is_finalized": bool(line.is_finalized),
            "net_profit_krw": int(line.net_profit_krw or 0),
            "actor": str(actor or "system"),
        }


def set_ad_attribution(
    settlement_line_id: int,
    *,
    status: str,
    ad_cost_krw: int | None,
) -> dict[str, Any]:
    ensure_os_schema()
    normalized = str(status or "").strip().lower()
    if normalized not in AD_ATTRIBUTION_STATES:
        raise ValueError(f"허용되지 않은 광고 귀속 상태입니다: {status}")

    if normalized == "unattributed":
        amount = None if ad_cost_krw is None else max(0, int(ad_cost_krw))
    elif normalized == "not_run":
        if ad_cost_krw not in (None, 0):
            raise ValueError("광고 미집행 상태에서는 광고비가 0원이어야 합니다.")
        amount = 0
    else:
        if ad_cost_krw is None or int(ad_cost_krw) < 0:
            raise ValueError("광고 귀속 완료에는 0원 이상의 확정 광고비가 필요합니다.")
        amount = int(ad_cost_krw)

    with get_db() as db:
        line = db.get(OSSettlementLine, int(settlement_line_id))
        if line is None:
            raise LookupError("정산 원장을 찾을 수 없습니다.")
        if line.is_finalized:
            raise ValueError("확정된 정산 원장의 광고 귀속 상태는 직접 수정할 수 없습니다.")

        line.ad_cost_attribution_status = normalized
        line.ad_cost_krw = amount
        line.net_profit_krw = calculate_net_profit_krw(line)
        db.flush()

        auto_finalized = False
        blockers = settlement_confirmation_blockers(db, line)
        if not blockers and str(line.settlement_stage or "estimated") == "estimated":
            SETTLEMENT_STAGES.require("estimated", "confirmed")
            line.settlement_stage = "confirmed"
            line.is_finalized = True
            line.finalized_at = datetime.utcnow()
            line.status = "settled"
            line.settled_at = line.settled_at or line.finalized_at
            auto_finalized = True

        db.commit()
        return {
            "ok": True,
            "settlement_line_id": int(line.id),
            "ad_cost_attribution_status": normalized,
            "ad_cost_krw": line.ad_cost_krw,
            "net_profit_krw": int(line.net_profit_krw or 0),
            "settlement_stage": str(line.settlement_stage or "estimated"),
            "is_finalized": bool(line.is_finalized),
            "auto_finalized": auto_finalized,
            "blockers": [] if auto_finalized else blockers,
        }
