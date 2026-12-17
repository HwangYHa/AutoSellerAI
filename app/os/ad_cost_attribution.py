"""Durable exact-match advertising-cost ingestion and attribution."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.models import (
    OSAdCostObservation,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.schema import ensure_os_schema
from app.os.settlement_truth import apply_ad_cost_attribution


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def ingest_ad_cost_observation(
    *,
    tenant_id: int = 1,
    platform: str,
    account_key: str = "default",
    source_key: str,
    observation_type: str,
    amount_krw: int,
    external_order_id: str = "",
    external_item_id: str = "",
    product_id: int | None = None,
    listing_id: int | None = None,
    source_type: str = "",
    occurred_at: datetime | None = None,
    raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Idempotently store one provider/report advertising fact."""
    ensure_os_schema()
    platform = str(platform or "").strip().lower()
    account_key = str(account_key or "default").strip() or "default"
    source_key = str(source_key or "").strip()
    observation_type = str(observation_type or "").strip().lower()
    amount = int(amount_krw)

    if not platform:
        raise ValueError("platform is required")
    if not source_key:
        raise ValueError("source_key is required")
    if observation_type not in {"spend", "not_run"}:
        raise ValueError("observation_type must be spend or not_run")
    if observation_type == "spend" and amount <= 0:
        raise ValueError("spend requires amount_krw > 0")
    if observation_type == "not_run" and amount != 0:
        raise ValueError("not_run requires amount_krw = 0")

    with get_db() as db:
        row = db.query(OSAdCostObservation).filter_by(
            tenant_id=int(tenant_id),
            platform=platform,
            account_key=account_key,
            source_key=source_key,
        ).first()
        created = row is None
        if row is None:
            row = OSAdCostObservation(
                tenant_id=int(tenant_id),
                platform=platform,
                account_key=account_key,
                source_key=source_key,
            )
            db.add(row)

        previous_item_id = (
            int(row.attributed_order_item_id)
            if row.attributed_order_item_id is not None
            else None
        )
        previous_identity = (
            str(row.external_order_id or ""),
            str(row.external_item_id or ""),
        )
        material_before = (
            str(row.observation_type or ""),
            int(row.amount_krw or 0),
            *previous_identity,
        )
        material_after = (
            observation_type,
            amount,
            str(external_order_id or ""),
            str(external_item_id or ""),
        )

        row.observation_type = observation_type
        row.amount_krw = amount
        row.external_order_id = str(external_order_id or "")
        row.external_item_id = str(external_item_id or "")
        row.product_id = int(product_id) if product_id else None
        row.listing_id = int(listing_id) if listing_id else None
        row.source_type = str(source_type or "")[:60]
        row.raw_json = _json(raw or {})
        row.occurred_at = occurred_at or row.occurred_at or datetime.utcnow()

        if created or material_before != material_after:
            row.attribution_status = "pending"
            row.attributed_order_item_id = None
            row.settlement_line_id = None
            row.attributed_at = None

        db.flush()

        current_identity = (
            str(row.external_order_id or ""),
            str(row.external_item_id or ""),
        )
        if (
            previous_item_id is not None
            and previous_identity != current_identity
        ):
            old_line = (
                db.query(OSSettlementLine)
                .filter(
                    OSSettlementLine.tenant_id == int(tenant_id),
                    OSSettlementLine.order_item_id == int(previous_item_id),
                )
                .first()
            )
            if old_line is not None:
                _recompute_item_ad_truth(db, int(previous_item_id), old_line)

        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "created": created,
            "observation_id": int(row.id),
            "attribution_status": str(row.attribution_status),
        }


def _match_order_item(db, observation: OSAdCostObservation) -> tuple[OSSalesOrderItem | None, str]:
    external_order_id = str(observation.external_order_id or "").strip()
    if not external_order_id:
        return None, "unmatched"

    orders = (
        db.query(OSSalesOrder)
        .filter(
            OSSalesOrder.tenant_id == int(observation.tenant_id),
            OSSalesOrder.platform == str(observation.platform or ""),
            OSSalesOrder.account_key == str(observation.account_key or "default"),
            OSSalesOrder.external_order_id == external_order_id,
        )
        .all()
    )
    if len(orders) != 1:
        return None, "ambiguous" if len(orders) > 1 else "unmatched"
    order = orders[0]

    external_item_id = str(observation.external_item_id or "").strip()
    items = (
        db.query(OSSalesOrderItem)
        .filter(
            OSSalesOrderItem.order_id == int(order.id),
            OSSalesOrderItem.status != "cancelled",
        )
        .all()
    )
    if external_item_id:
        exact = [row for row in items if str(row.external_item_id or "") == external_item_id]
        if len(exact) == 1:
            return exact[0], "matched"
        return None, "ambiguous" if len(exact) > 1 else "unmatched"

    if len(items) == 1:
        return items[0], "matched"
    return None, "ambiguous" if len(items) > 1 else "unmatched"


def _recompute_item_ad_truth(db, item_id: int, line: OSSettlementLine) -> None:
    observations = (
        db.query(OSAdCostObservation)
        .filter(
            OSAdCostObservation.tenant_id == int(line.tenant_id),
            OSAdCostObservation.attributed_order_item_id == int(item_id),
            OSAdCostObservation.attribution_status == "attributed",
        )
        .all()
    )
    spend_total = sum(
        int(row.amount_krw or 0)
        for row in observations
        if str(row.observation_type or "") == "spend"
    )
    has_not_run = any(
        str(row.observation_type or "") == "not_run"
        for row in observations
    )
    if spend_total > 0:
        apply_ad_cost_attribution(
            db,
            line,
            status="attributed",
            ad_cost_krw=spend_total,
            source_ref=f"ad-observations:item:{int(item_id)}:total",
        )
    elif has_not_run:
        apply_ad_cost_attribution(
            db,
            line,
            status="not_run",
            ad_cost_krw=0,
            source_ref=f"ad-observations:item:{int(item_id)}:not-run",
        )
    else:
        # A provider correction can move the only observation to another item.
        # Clear the old ledger amount first, then mark attribution uncertain.
        apply_ad_cost_attribution(
            db,
            line,
            status="attributed",
            ad_cost_krw=0,
            source_ref=f"ad-observations:item:{int(item_id)}:cleared",
        )
        apply_ad_cost_attribution(
            db,
            line,
            status="unattributed",
            ad_cost_krw=0,
            source_ref=f"ad-observations:item:{int(item_id)}:unattributed",
        )


def attribute_pending_ad_costs(
    *,
    tenant_id: int = 1,
    limit: int = 1000,
) -> dict[str, Any]:
    """Attribute only exact order-item matches; never guess across multi-item orders."""
    ensure_os_schema()
    max_rows = max(1, min(int(limit), 10000))
    with get_db() as db:
        ids = [
            int(row.id)
            for row in (
                db.query(OSAdCostObservation)
                .filter(
                    OSAdCostObservation.tenant_id == int(tenant_id),
                    OSAdCostObservation.attribution_status.in_(
                        ["pending", "unmatched", "ambiguous"]
                    ),
                )
                .order_by(OSAdCostObservation.id.asc())
                .limit(max_rows)
                .all()
            )
        ]

    stats: dict[str, Any] = {
        "ok": True,
        "tenant_id": int(tenant_id),
        "scanned": len(ids),
        "attributed": 0,
        "pending_settlement": 0,
        "ambiguous": 0,
        "unmatched": 0,
        "details": [],
    }

    for observation_id in ids:
        with get_db() as db:
            row = db.get(OSAdCostObservation, int(observation_id))
            if row is None:
                continue

            item, match_status = _match_order_item(db, row)
            if item is None:
                row.attribution_status = match_status
                db.commit()
                stats[match_status] += 1
                stats["details"].append({
                    "observation_id": int(row.id),
                    "status": match_status,
                    "external_order_id": str(row.external_order_id or ""),
                    "external_item_id": str(row.external_item_id or ""),
                })
                continue

            line = (
                db.query(OSSettlementLine)
                .filter(
                    OSSettlementLine.tenant_id == int(tenant_id),
                    OSSettlementLine.order_item_id == int(item.id),
                )
                .first()
            )
            if line is None:
                row.attribution_status = "pending"
                row.attributed_order_item_id = int(item.id)
                db.commit()
                stats["pending_settlement"] += 1
                stats["details"].append({
                    "observation_id": int(row.id),
                    "order_item_id": int(item.id),
                    "status": "pending_settlement",
                })
                continue

            row.attribution_status = "attributed"
            row.attributed_order_item_id = int(item.id)
            row.settlement_line_id = int(line.id)
            row.attributed_at = datetime.utcnow()
            db.flush()

            _recompute_item_ad_truth(db, int(item.id), line)
            db.commit()
            stats["attributed"] += 1
            stats["details"].append({
                "observation_id": int(row.id),
                "order_item_id": int(item.id),
                "settlement_line_id": int(line.id),
                "status": "attributed",
                "ad_cost_krw": int(line.ad_cost_krw or 0),
                "ad_cost_attribution_status": str(line.ad_cost_attribution_status or ""),
                "is_finalized": bool(line.is_finalized),
            })

    return stats


def ad_attribution_status(*, tenant_id: int = 1) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        counts = dict(
            db.query(
                OSAdCostObservation.attribution_status,
                func.count(OSAdCostObservation.id),
            )
            .filter(OSAdCostObservation.tenant_id == int(tenant_id))
            .group_by(OSAdCostObservation.attribution_status)
            .all()
        )
        total_spend = int(
            db.query(func.coalesce(func.sum(OSAdCostObservation.amount_krw), 0))
            .filter(
                OSAdCostObservation.tenant_id == int(tenant_id),
                OSAdCostObservation.observation_type == "spend",
            )
            .scalar()
            or 0
        )

    return {
        "ok": True,
        "tenant_id": int(tenant_id),
        "observations": sum(int(value) for value in counts.values()),
        "pending": int(counts.get("pending", 0)),
        "attributed": int(counts.get("attributed", 0)),
        "ambiguous": int(counts.get("ambiguous", 0)),
        "unmatched": int(counts.get("unmatched", 0)),
        "observed_spend_krw": total_spend,
    }
