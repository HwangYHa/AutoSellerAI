"""Deterministic advertisement-cost ingestion and order-item attribution.

Only exact marketplace identities may become confirmed item-level ad cost.
Product/campaign-level facts are retained as unresolved evidence and never guessed
onto an order item.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any

from app.db import get_db
from app.os.models import (
    OSAdCostFact,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.schema import ensure_os_schema
from app.os.settlement_truth import (
    apply_ad_cost_attribution,
    recompute_settlement_summary,
    sync_settlement_total,
)


_ALLOWED_ATTRIBUTION = {"not_run", "unattributed", "attributed"}
_ALLOWED_MATCH = {"pending", "pending_settlement", "matched", "unmatched", "ambiguous"}


def _dumps(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def _fact_key(
    *,
    platform: str,
    source_type: str,
    source_ref: str,
    external_order_id: str,
    external_item_id: str,
    external_product_id: str,
) -> str:
    # source_ref identifies one immutable source row/event. Matching identities
    # are deliberately excluded because providers may correct order/item linkage
    # later while the source row remains the same fact.
    raw = "|".join(
        [
            str(platform or "").strip().lower(),
            str(source_type or "report").strip().lower(),
            str(source_ref or "").strip(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def _normalize_fact(raw: dict[str, Any]) -> dict[str, Any]:
    platform = str(raw.get("platform") or "").strip().lower()
    source_type = str(raw.get("source_type") or "report").strip().lower()
    source_ref = str(raw.get("source_ref") or "").strip()
    external_order_id = str(raw.get("external_order_id") or "").strip()
    external_item_id = str(raw.get("external_item_id") or "").strip()
    external_product_id = str(raw.get("external_product_id") or "").strip()
    attribution_status = str(raw.get("attribution_status") or "unattributed").strip().lower()
    amount = int(raw.get("ad_cost_krw") or 0)

    if not platform:
        raise ValueError("platform is required")
    if not source_ref:
        raise ValueError("source_ref is required")
    if attribution_status not in _ALLOWED_ATTRIBUTION:
        raise ValueError(f"unsupported attribution_status: {attribution_status}")
    if amount < 0:
        raise ValueError("ad_cost_krw must be non-negative")
    if attribution_status == "not_run" and amount != 0:
        raise ValueError("not_run requires ad_cost_krw=0")

    observed_at = raw.get("observed_at")
    if observed_at is not None and not isinstance(observed_at, datetime):
        token = str(observed_at or "").strip()
        if token:
            observed_at = datetime.fromisoformat(token.replace("Z", "+00:00"))
        else:
            observed_at = None

    key = str(raw.get("fact_key") or "").strip() or _fact_key(
        platform=platform,
        source_type=source_type,
        source_ref=source_ref,
        external_order_id=external_order_id,
        external_item_id=external_item_id,
        external_product_id=external_product_id,
    )

    return {
        "fact_key": key[:200],
        "platform": platform[:40],
        "source_type": source_type[:60],
        "source_ref": source_ref[:240],
        "external_order_id": external_order_id[:220],
        "external_item_id": external_item_id[:220],
        "external_product_id": external_product_id[:220],
        "attribution_status": attribution_status,
        "ad_cost_krw": amount,
        "raw_json": _dumps(raw.get("raw") or raw),
        "observed_at": observed_at,
    }


def ingest_ad_cost_facts(
    *,
    tenant_id: int,
    facts: list[dict[str, Any]],
    reconcile: bool = True,
) -> dict[str, Any]:
    """Idempotently upsert advertisement facts and optionally reconcile them."""
    ensure_os_schema()
    tid = int(tenant_id)
    if not facts:
        return {
            "ok": True,
            "received": 0,
            "created": 0,
            "updated": 0,
            "reconcile": reconcile_ad_cost_facts(tenant_id=tid) if reconcile else None,
        }
    if len(facts) > 2000:
        raise ValueError("한 번에 최대 2000개 광고비 사실만 가져올 수 있습니다.")

    normalized = [_normalize_fact(dict(row or {})) for row in facts]
    created = 0
    updated = 0

    with get_db() as db:
        for data in normalized:
            row = db.query(OSAdCostFact).filter(
                OSAdCostFact.tenant_id == tid,
                OSAdCostFact.fact_key == data["fact_key"],
            ).first()
            if row is None:
                create_data = dict(data)
                create_data["observed_at"] = create_data.get("observed_at") or datetime.utcnow()
                row = OSAdCostFact(
                    tenant_id=tid,
                    **create_data,
                    match_status="pending",
                )
                db.add(row)
                created += 1
                continue

            compare_fields = (
                "platform",
                "source_type",
                "source_ref",
                "external_order_id",
                "external_item_id",
                "external_product_id",
                "attribution_status",
                "ad_cost_krw",
                "raw_json",
            )
            changed = any(getattr(row, field) != data[field] for field in compare_fields)
            if data.get("observed_at") is not None and row.observed_at != data["observed_at"]:
                changed = True

            for field in compare_fields:
                setattr(row, field, data[field])
            if data.get("observed_at") is not None:
                row.observed_at = data["observed_at"]
            if changed:
                row.match_status = "pending"
                # Preserve the previous item link until reconciliation starts.
                # reconcile_ad_cost_facts() adds it to the affected set before
                # resolving the corrected identity, so both the old and new
                # SettlementLine are recalculated without mutating history.
                row.matched_settlement_line_id = None
                row.matched_at = None
                updated += 1
        db.commit()

    result = {
        "ok": True,
        "received": len(normalized),
        "created": created,
        "updated": updated,
    }
    if reconcile:
        result["reconcile"] = reconcile_ad_cost_facts(tenant_id=tid)
    return result


def _match_order_item(db, fact: OSAdCostFact) -> tuple[str, OSSalesOrderItem | None]:
    tid = int(fact.tenant_id)
    platform = str(fact.platform or "").strip().lower()
    order_key = str(fact.external_order_id or "").strip()
    item_key = str(fact.external_item_id or "").strip()

    if order_key:
        orders = db.query(OSSalesOrder).filter(
            OSSalesOrder.tenant_id == tid,
            OSSalesOrder.platform == platform,
            OSSalesOrder.external_order_id == order_key,
        ).all()
        if not orders:
            return "unmatched", None
        if len(orders) != 1:
            return "ambiguous", None

        items = db.query(OSSalesOrderItem).filter(
            OSSalesOrderItem.order_id == int(orders[0].id)
        ).all()
        if item_key:
            exact = [row for row in items if str(row.external_item_id or "") == item_key]
            if len(exact) == 1:
                return "matched", exact[0]
            return ("ambiguous", None) if len(exact) > 1 else ("unmatched", None)

        if len(items) == 1:
            return "matched", items[0]
        return "ambiguous", None

    if item_key:
        rows = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSalesOrder.tenant_id == tid,
                OSSalesOrder.platform == platform,
                OSSalesOrderItem.external_item_id == item_key,
            )
            .all()
        )
        if len(rows) == 1:
            return "matched", rows[0]
        return ("ambiguous", None) if len(rows) > 1 else ("unmatched", None)

    # A product/campaign identifier alone is insufficient for confirmed
    # order-item P&L. Keep the fact, but never allocate it heuristically.
    return "unmatched", None


def _reset_line_ad_cost(db, line: OSSettlementLine, *, reason: str) -> None:
    current = int(line.ad_cost_krw or 0)
    if current:
        sync_settlement_total(
            db,
            tenant_id=int(line.tenant_id),
            order_item_id=int(line.order_item_id),
            settlement_line_id=int(line.id),
            fulfillment_id=int(line.fulfillment_id) if line.fulfillment_id else None,
            entry_type="ad_cost",
            target_amount_krw=0,
            source_type="ad_attribution",
            source_ref=f"ad-facts-reset:{line.order_item_id}:{reason}:{datetime.utcnow().isoformat()}",
            is_confirmed=True,
            observed_at=datetime.utcnow(),
            metadata={"reason": reason},
        )
        recompute_settlement_summary(db, line)


def _apply_item_group(db, *, tenant_id: int, order_item_id: int) -> str:
    line = db.query(OSSettlementLine).filter(
        OSSettlementLine.tenant_id == int(tenant_id),
        OSSettlementLine.order_item_id == int(order_item_id),
    ).first()
    if line is None:
        return "pending_settlement"

    rows = db.query(OSAdCostFact).filter(
        OSAdCostFact.tenant_id == int(tenant_id),
        OSAdCostFact.matched_order_item_id == int(order_item_id),
        OSAdCostFact.match_status == "matched",
    ).order_by(OSAdCostFact.id.asc()).all()

    attributed = [row for row in rows if row.attribution_status == "attributed"]
    unresolved = [row for row in rows if row.attribution_status == "unattributed"]
    not_run = [row for row in rows if row.attribution_status == "not_run"]

    if attributed:
        amount = sum(int(row.ad_cost_krw or 0) for row in attributed)
        signature = hashlib.sha256(
            "|".join(
                f"{row.fact_key}:{int(row.ad_cost_krw or 0)}:{row.updated_at}"
                for row in attributed
            ).encode("utf-8")
        ).hexdigest()[:24]
        apply_ad_cost_attribution(
            db,
            line,
            status="attributed",
            ad_cost_krw=amount,
            source_ref=f"ad-facts:{order_item_id}:{signature}",
            observed_at=max(row.observed_at for row in attributed if row.observed_at),
        )
    elif not_run:
        signature = hashlib.sha256(
            "|".join(f"{row.fact_key}:{row.updated_at}" for row in not_run).encode("utf-8")
        ).hexdigest()[:24]
        apply_ad_cost_attribution(
            db,
            line,
            status="not_run",
            ad_cost_krw=0,
            source_ref=f"ad-facts:{order_item_id}:{signature}",
        )
    else:
        _reset_line_ad_cost(db, line, reason="no-resolved-facts")
        line.ad_cost_attribution_status = "unattributed"
        line.settlement_stage = "estimated"
        line.is_finalized = False
        line.finalized_at = None

    if unresolved:
        # Preserve any precisely attributed portion in the estimated P&L, but
        # block confirmed profit while unresolved ad evidence remains.
        line.ad_cost_attribution_status = "unattributed"
        line.settlement_stage = "estimated"
        line.is_finalized = False
        line.finalized_at = None

    db.add(line)
    db.flush()
    return str(line.ad_cost_attribution_status or "unattributed")


def reconcile_ad_cost_facts(
    *,
    tenant_id: int | None = None,
    limit: int = 5000,
) -> dict[str, Any]:
    """Match precise ad facts and push deterministic totals into SettlementLine."""
    ensure_os_schema()
    limit = max(1, min(int(limit), 20000))
    stats = {
        "scanned": 0,
        "matched": 0,
        "pending_settlement": 0,
        "unmatched": 0,
        "ambiguous": 0,
        "settlement_lines_updated": 0,
    }

    with get_db() as db:
        query = db.query(OSAdCostFact)
        if tenant_id is not None:
            query = query.filter(OSAdCostFact.tenant_id == int(tenant_id))
        facts = query.order_by(OSAdCostFact.id.asc()).limit(limit).all()
        affected: set[tuple[int, int]] = set()

        for fact in facts:
            stats["scanned"] += 1
            if fact.matched_order_item_id:
                affected.add((int(fact.tenant_id), int(fact.matched_order_item_id)))

            match_status, item = _match_order_item(db, fact)
            fact.matched_order_item_id = int(item.id) if item is not None else None
            fact.matched_settlement_line_id = None
            fact.matched_at = None

            if item is not None:
                line = db.query(OSSettlementLine).filter(
                    OSSettlementLine.tenant_id == int(fact.tenant_id),
                    OSSettlementLine.order_item_id == int(item.id),
                ).first()
                affected.add((int(fact.tenant_id), int(item.id)))
                if line is None:
                    fact.match_status = "pending_settlement"
                    stats["pending_settlement"] += 1
                    continue
                fact.match_status = "matched"
                fact.matched_settlement_line_id = int(line.id)
                fact.matched_at = datetime.utcnow()
                stats["matched"] += 1
            else:
                fact.match_status = match_status if match_status in _ALLOWED_MATCH else "unmatched"
                stats[fact.match_status] = int(stats.get(fact.match_status, 0)) + 1

        db.flush()

        for tid, item_id in sorted(affected):
            status = _apply_item_group(
                db,
                tenant_id=tid,
                order_item_id=item_id,
            )
            if status != "pending_settlement":
                stats["settlement_lines_updated"] += 1

        db.commit()

    return stats


def ad_cost_fact_status(
    *,
    tenant_id: int,
    limit: int = 200,
) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        query = db.query(OSAdCostFact).filter(OSAdCostFact.tenant_id == int(tenant_id))
        rows = query.order_by(OSAdCostFact.updated_at.desc(), OSAdCostFact.id.desc()).limit(
            max(1, min(int(limit), 1000))
        ).all()
        counts = {
            status: int(
                query.filter(OSAdCostFact.match_status == status).count()
            )
            for status in _ALLOWED_MATCH
        }
        return {
            "metrics": {
                "facts": int(query.count()),
                **counts,
            },
            "items": [
                {
                    "id": int(row.id),
                    "fact_key": str(row.fact_key or ""),
                    "platform": str(row.platform or ""),
                    "source_type": str(row.source_type or ""),
                    "source_ref": str(row.source_ref or ""),
                    "external_order_id": str(row.external_order_id or ""),
                    "external_item_id": str(row.external_item_id or ""),
                    "external_product_id": str(row.external_product_id or ""),
                    "attribution_status": str(row.attribution_status or ""),
                    "ad_cost_krw": int(row.ad_cost_krw or 0),
                    "match_status": str(row.match_status or ""),
                    "matched_order_item_id": row.matched_order_item_id,
                    "matched_settlement_line_id": row.matched_settlement_line_id,
                    "observed_at": row.observed_at,
                    "matched_at": row.matched_at,
                    "updated_at": row.updated_at,
                }
                for row in rows
            ],
        }
