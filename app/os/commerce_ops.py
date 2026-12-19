"""Commerce operations services inspired by multi-market OMS workflows.

Provides local operational controls without bypassing marketplace/supplier safety gates:
- reusable marketplace-item -> canonical product matching rules
- shipment hold/release and delay visibility
- claim ingestion/read model
- supplier order export rows for manual/partner handoff
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.domain_events import stage_workflow_event
from app.os.commerce_ops_models import OSOrderClaim, OSOrderOpsState, OSProductMatchRule
from app.os.models import OSAuditEvent, OSFulfillment, OSProduct, OSProductVariant, OSSalesOrder, OSSalesOrderItem, OSSupplierOffer
from app.os.schema import ensure_os_schema
from app.os.state import CLAIM_STATES, ORDER_ITEM_STATES, ORDER_STATES, transition_to_reachable_status


def save_match_rule(
    *,
    platform: str,
    external_item_id: str,
    product_id: int,
    variant_id: int | None = None,
    supplier_offer_id: int | None = None,
    external_product_id: str = "",
    note: str = "",
) -> dict[str, Any]:
    ensure_os_schema()
    platform = str(platform or "").strip().lower()
    external_item_id = str(external_item_id or "").strip()
    if not platform or not external_item_id:
        return {"ok": False, "error": "판매채널과 외부 품목 ID가 필요합니다."}
    with get_db() as db:
        product = db.query(OSProduct).filter_by(id=int(product_id)).first()
        if not product:
            return {"ok": False, "error": "연결할 Product가 없습니다."}
        if variant_id and not db.query(OSProductVariant).filter_by(id=int(variant_id), product_id=product.id).first():
            return {"ok": False, "error": "선택한 Variant가 Product와 일치하지 않습니다."}
        if supplier_offer_id and not db.query(OSSupplierOffer).filter_by(id=int(supplier_offer_id), product_id=product.id).first():
            return {"ok": False, "error": "선택한 공급처 Offer가 Product와 일치하지 않습니다."}
        row = db.query(OSProductMatchRule).filter_by(platform=platform, external_item_id=external_item_id).first()
        if not row:
            row = OSProductMatchRule(platform=platform, external_item_id=external_item_id, product_id=product.id)
            db.add(row)
        row.external_product_id = str(external_product_id or "")
        row.product_id = product.id
        row.variant_id = int(variant_id) if variant_id else None
        row.supplier_offer_id = int(supplier_offer_id) if supplier_offer_id else None
        row.enabled = True
        row.note = str(note or "")[:400]
        db.commit()
        return {"ok": True, "rule_id": row.id}


def apply_match_rules(limit: int = 500) -> dict[str, Any]:
    """Apply deterministic rules to currently unlinked order items.

    Exact marketplace external_item_id match only. This deliberately avoids fuzzy
    matching that could route a real customer order to the wrong supplier product.
    """
    ensure_os_schema()
    matched = 0
    skipped = 0
    with get_db() as db:
        items = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(OSSalesOrderItem.product_id.is_(None))
            .order_by(OSSalesOrderItem.id.asc())
            .limit(max(1, int(limit)))
            .all()
        )
        for item in items:
            order = db.query(OSSalesOrder).filter_by(id=item.order_id).first()
            rule = (
                db.query(OSProductMatchRule)
                .filter_by(platform=str(order.platform or "").lower(), external_item_id=str(item.external_item_id or ""), enabled=True)
                .order_by(OSProductMatchRule.priority.asc(), OSProductMatchRule.id.asc())
                .first()
            )
            if not rule:
                skipped += 1
                continue
            item.product_id = rule.product_id
            item.variant_id = rule.variant_id
            item.supplier_offer_id = rule.supplier_offer_id
            if item.status == "exception" and item.exception_code in {"UNLINKED_PRODUCT", "PRODUCT_MATCH_REQUIRED"}:
                item.status = "ready"
                item.exception_code = ""
            matched += 1
        db.commit()
    return {"ok": True, "matched": matched, "skipped": skipped}


def set_shipment_hold(
    order_item_ids: list[int],
    *,
    hold: bool,
    reason: str = "",
    tenant_id: int = 1,
    actor: str = "user",
) -> dict[str, Any]:
    """Bulk hold/release shipment controls within one tenant.

    Claim-generated holds cannot be released by a generic bulk action. The claim
    lifecycle must reach a terminal state first.
    """
    ensure_os_schema()
    tid = int(tenant_id)
    updated_ids: list[int] = []
    blocked_claim_ids: list[int] = []
    missing_ids: list[int] = []

    with get_db() as db:
        for raw_id in order_item_ids:
            item_id = int(raw_id)
            item = (
                db.query(OSSalesOrderItem)
                .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
                .filter(
                    OSSalesOrderItem.id == item_id,
                    OSSalesOrder.tenant_id == tid,
                )
                .first()
            )
            if item is None:
                missing_ids.append(item_id)
                continue

            row = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            if not row:
                row = OSOrderOpsState(order_item_id=item_id)
                db.add(row)
                db.flush()

            if row.claim_blocked:
                # Claim lifecycle owns this hold. Generic bulk controls must not
                # release it or overwrite its claim-generated reason.
                if not hold:
                    blocked_claim_ids.append(item_id)
                continue

            before_hold = bool(row.shipment_hold)
            before_reason = str(row.hold_reason or "")
            row.shipment_hold = bool(hold)
            row.hold_reason = (
                f"[MANUAL] {str(reason or 'operator hold').strip()}"[:500]
                if hold else ""
            )
            if before_hold == row.shipment_hold and before_reason == row.hold_reason:
                continue

            stage_workflow_event(
                db,
                tenant_id=tid,
                workflow_event_type="order_item.shipment_hold.changed",
                aggregate_type="order_item",
                aggregate_id=item_id,
                facts={
                    "order_item_id": item_id,
                    "shipment_hold": bool(row.shipment_hold),
                    "previous_hold": before_hold,
                    "reason": row.hold_reason,
                    "previous_reason": before_reason,
                    "actor": actor,
                },
            )
            db.add(OSAuditEvent(
                tenant_id=tid,
                actor=str(actor or "user")[:120],
                action="shipment.hold" if hold else "shipment.release",
                entity_type="order_item",
                entity_id=str(item_id),
                data_json=json.dumps(
                    {
                        "reason": row.hold_reason,
                        "previous_hold": before_hold,
                        "previous_reason": before_reason,
                    },
                    ensure_ascii=False,
                    default=str,
                ),
            ))
            updated_ids.append(item_id)

        db.commit()

    return {
        "ok": True,
        "tenant_id": tid,
        "hold": bool(hold),
        "updated": len(updated_ids),
        "updated_ids": updated_ids,
        "blocked_by_claim": len(blocked_claim_ids),
        "blocked_claim_item_ids": blocked_claim_ids,
        "missing": len(missing_ids),
        "missing_ids": missing_ids,
    }

def set_shipment_deadline(order_item_ids: list[int], *, hours_from_now: int = 24) -> dict[str, Any]:
    ensure_os_schema()
    deadline = datetime.utcnow() + timedelta(hours=max(1, int(hours_from_now)))
    updated = 0
    with get_db() as db:
        for raw_id in order_item_ids:
            item_id = int(raw_id)
            if not db.query(OSSalesOrderItem).filter_by(id=item_id).first():
                continue
            row = db.query(OSOrderOpsState).filter_by(order_item_id=item_id).first()
            if not row:
                row = OSOrderOpsState(order_item_id=item_id)
                db.add(row)
            row.shipment_deadline = deadline
            row.delay_notified = False
            updated += 1
        db.commit()
    return {"ok": True, "updated": updated, "shipment_deadline": deadline.isoformat()}


_CLAIM_ACTIVE = frozenset({"requested", "approved", "processing"})
_CLAIM_TERMINAL = frozenset({"completed", "rejected", "cancelled"})


def normalize_claim_status(value: Any) -> str:
    """Map marketplace-specific claim states into the canonical lifecycle."""
    raw = str(value or "requested").strip().upper().replace("-", "_").replace(" ", "_")
    if not raw:
        return "requested"

    if any(token in raw for token in ("COMPLETE", "COMPLETED", "FINISH", "DONE")):
        return "completed"
    if any(token in raw for token in ("REJECT", "REFUSE", "DENY")):
        return "rejected"
    if any(token in raw for token in ("CANCELLED", "CANCELED", "WITHDRAW")):
        return "cancelled"
    if any(token in raw for token in ("APPROV", "ACCEPT")):
        return "approved"
    if any(token in raw for token in ("PROCESS", "PROGRESS", "RETURNING", "EXCHANGING", "COLLECT")):
        return "processing"
    return "requested"


def _claim_generated_hold(reason: str) -> bool:
    text = str(reason or "").upper()
    return text.startswith("[CLAIM]") or " CLAIM:" in text


def _cancel_order_item_for_completed_claim(
    db,
    *,
    order: OSSalesOrder | None,
    item: OSSalesOrderItem | None,
    claim: OSOrderClaim,
) -> tuple[int, int]:
    """Apply a completed pre-shipment cancellation to canonical order state."""
    if not order or not item or str(claim.claim_type or "") != "cancel" or claim.status != "completed":
        return 0, 0

    item_cancelled = 0
    order_cancelled = 0
    if item.status not in {"cancelled", "shipped", "completed"}:
        try:
            transition_to_reachable_status(
                db,
                item,
                ORDER_ITEM_STATES,
                "cancelled",
                entity_type="order_item",
                actor="claim-sync",
                reason="marketplace cancellation completed",
                metadata={"claim_id": int(claim.id), "claim_type": claim.claim_type},
            )
            item_cancelled = 1
        except ValueError:
            pass

    sibling_statuses = [
        str(row.status or "")
        for row in db.query(OSSalesOrderItem).filter(
            OSSalesOrderItem.order_id == int(order.id)
        ).all()
    ]
    if sibling_statuses and all(status == "cancelled" for status in sibling_statuses):
        if order.status not in {"cancelled", "shipped", "completed"}:
            try:
                transition_to_reachable_status(
                    db,
                    order,
                    ORDER_STATES,
                    "cancelled",
                    entity_type="order",
                    actor="claim-sync",
                    reason="all order items cancelled by marketplace claim",
                    metadata={"claim_id": int(claim.id)},
                )
                order_cancelled = 1
            except ValueError:
                pass
    return item_cancelled, order_cancelled


def find_order_item_by_marketplace_ref(db, order: OSSalesOrder, external_item_id: str) -> OSSalesOrderItem | None:
    """Resolve a marketplace item ID, or an unambiguous Coupang option within its order."""
    from app.db import PlatformOrder

    items = db.query(OSSalesOrderItem).filter_by(order_id=order.id)
    item = items.filter_by(external_item_id=external_item_id).first()
    if item or order.platform != "coupang":
        return item
    matching_lines = db.query(PlatformOrder.platform_item_id).filter_by(
        platform="coupang", platform_order_id=order.external_order_id, vendor_item_id=external_item_id,
    )
    candidates = items.filter(OSSalesOrderItem.external_item_id.in_(matching_lines)).limit(2).all()
    return candidates[0] if len(candidates) == 1 else None


def ingest_claims(
    claims: list[dict[str, Any]],
    *,
    tenant_id: int = 1,
) -> dict[str, Any]:
    """Normalize marketplace claims into the canonical, tenant-scoped lifecycle."""
    ensure_os_schema()
    tid = int(tenant_id)
    inserted = 0
    updated = 0
    blocked = 0
    released = 0
    events = 0
    state_transitions = 0
    state_conflicts = 0
    cancelled_items = 0
    cancelled_orders = 0

    with get_db() as db:
        for payload in claims:
            platform = str(payload.get("platform") or "").strip().lower()
            external_claim_id = str(payload.get("external_claim_id") or "").strip()
            if not platform or not external_claim_id:
                continue

            external_order_id = str(payload.get("external_order_id") or "")
            external_item_id = str(payload.get("external_item_id") or "")
            account_key = str(payload.get("account_key") or "").strip()

            order_query = db.query(OSSalesOrder).filter(
                OSSalesOrder.tenant_id == tid,
                OSSalesOrder.platform == platform,
                OSSalesOrder.external_order_id == external_order_id,
            )
            if account_key:
                order_query = order_query.filter(OSSalesOrder.account_key == account_key)
            order = order_query.order_by(OSSalesOrder.id.asc()).first() if external_order_id else None

            item = None
            if order and external_item_id:
                item = find_order_item_by_marketplace_ref(db, order, external_item_id)

            row = db.query(OSOrderClaim).filter_by(
                tenant_id=tid,
                platform=platform,
                external_claim_id=external_claim_id,
            ).first()
            created = row is None
            if row is None:
                row = OSOrderClaim(
                    tenant_id=tid,
                    platform=platform,
                    external_claim_id=external_claim_id,
                    claim_type=str(payload.get("claim_type") or "cancel").strip().lower(),
                    status="requested",
                )
                db.add(row)
                db.flush()
                inserted += 1
                before = None
            else:
                before = (
                    str(row.claim_type or ""),
                    str(row.status or ""),
                    str(row.raw_status or ""),
                    str(row.reason or ""),
                    str(row.external_order_id or ""),
                    str(row.external_item_id or ""),
                    int(row.order_id) if row.order_id else None,
                    int(row.order_item_id) if row.order_item_id else None,
                )
                updated += 1

            raw_status = str(payload.get("status") or "requested")
            target_status = normalize_claim_status(raw_status)
            previous_status = str(row.status or "requested")

            row.tenant_id = tid
            row.order_id = int(order.id) if order else None
            row.order_item_id = int(item.id) if item else None
            row.external_order_id = external_order_id
            row.external_item_id = external_item_id
            row.claim_type = str(payload.get("claim_type") or row.claim_type or "cancel").strip().lower()
            row.raw_status = raw_status[:100]
            row.reason = str(payload.get("reason") or "")[:500]
            row.raw_json = json.dumps(payload.get("raw") or payload, ensure_ascii=False, default=str)

            if previous_status != target_status:
                try:
                    path = transition_to_reachable_status(
                        db,
                        row,
                        CLAIM_STATES,
                        target_status,
                        entity_type="claim",
                        actor="claim-sync",
                        reason="marketplace claim lifecycle observation",
                        metadata={
                            "platform": platform,
                            "external_claim_id": external_claim_id,
                            "raw_status": raw_status,
                            "claim_type": row.claim_type,
                            "order_id": int(order.id) if order else None,
                            "order_item_id": int(item.id) if item else None,
                        },
                    )
                    state_transitions += max(0, len(path) - 1)
                except ValueError:
                    state_conflicts += 1
                    stage_workflow_event(
                        db,
                        tenant_id=tid,
                        workflow_event_type="claim.state.conflict",
                        aggregate_type="claim",
                        aggregate_id=int(row.id),
                        facts={
                            "claim_id": int(row.id),
                            "canonical_status": previous_status,
                            "observed_status": target_status,
                            "raw_status": raw_status,
                            "platform": platform,
                            "external_claim_id": external_claim_id,
                        },
                    )

            active = row.status in _CLAIM_ACTIVE
            if row.status in _CLAIM_TERMINAL:
                row.resolved_at = row.resolved_at or datetime.utcnow()
            else:
                row.resolved_at = None

            if item:
                ops = db.query(OSOrderOpsState).filter_by(order_item_id=int(item.id)).first()
                if not ops:
                    ops = OSOrderOpsState(order_item_id=int(item.id))
                    db.add(ops)
                    db.flush()

                if active:
                    ops.claim_blocked = True
                    ops.shipment_hold = True
                    ops.hold_reason = (
                        f"[CLAIM] {str(row.claim_type or '').upper()}: {row.reason}"
                    )[:500]
                    blocked += 1
                else:
                    another_active = db.query(OSOrderClaim).filter(
                        OSOrderClaim.tenant_id == tid,
                        OSOrderClaim.order_item_id == int(item.id),
                        OSOrderClaim.id != int(row.id),
                        OSOrderClaim.status.in_(tuple(_CLAIM_ACTIVE)),
                    ).first()
                    if another_active is None:
                        was_blocked = bool(ops.claim_blocked)
                        ops.claim_blocked = False
                        if _claim_generated_hold(ops.hold_reason):
                            ops.shipment_hold = False
                            ops.hold_reason = ""
                        if was_blocked:
                            released += 1

            item_count, order_count = _cancel_order_item_for_completed_claim(
                db,
                order=order,
                item=item,
                claim=row,
            )
            cancelled_items += item_count
            cancelled_orders += order_count

            after = (
                str(row.claim_type or ""),
                str(row.status or ""),
                str(row.raw_status or ""),
                str(row.reason or ""),
                str(row.external_order_id or ""),
                str(row.external_item_id or ""),
                int(row.order_id) if row.order_id else None,
                int(row.order_item_id) if row.order_item_id else None,
            )
            if created or before != after:
                event_type = "claim.received" if created else "claim.status.changed"
                stage_workflow_event(
                    db,
                    tenant_id=tid,
                    workflow_event_type=event_type,
                    aggregate_type="claim",
                    aggregate_id=int(row.id),
                    facts={
                        "claim_id": int(row.id),
                        "platform": platform,
                        "external_claim_id": external_claim_id,
                        "external_order_id": str(row.external_order_id or ""),
                        "external_item_id": str(row.external_item_id or ""),
                        "claim_type": str(row.claim_type or ""),
                        "status": str(row.status or ""),
                        "raw_status": str(row.raw_status or ""),
                        "previous_status": before[1] if before else None,
                        "reason": str(row.reason or ""),
                        "active": active,
                        "order_id": int(order.id) if order else None,
                        "order_item_id": int(item.id) if item else None,
                        "shipment_blocked": bool(active and item),
                    },
                )
                events += 1

        db.commit()

    return {
        "ok": True,
        "tenant_id": tid,
        "inserted": inserted,
        "updated": updated,
        "blocked_order_items": blocked,
        "released_order_items": released,
        "cancelled_order_items": cancelled_items,
        "cancelled_orders": cancelled_orders,
        "workflow_events": events,
        "state_transitions": state_transitions,
        "state_conflicts": state_conflicts,
    }

def get_commerce_ops_dashboard(limit: int = 500) -> dict[str, Any]:
    ensure_os_schema()
    now = datetime.utcnow()
    with get_db() as db:
        items = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .order_by(OSSalesOrder.ordered_at.desc(), OSSalesOrderItem.id.desc())
            .limit(max(1, int(limit)))
            .all()
        )
        rows = []
        metrics = {"total": 0, "unmatched": 0, "held": 0, "delayed": 0, "claims": 0, "invoice_pending": 0, "exceptions": 0}
        active_claim_keys = {
            (x.platform, x.external_order_id, x.external_item_id)
            for x in db.query(OSOrderClaim).filter(OSOrderClaim.status.in_(["requested", "approved", "processing"])).all()
        }
        for item in items:
            order = db.query(OSSalesOrder).filter_by(id=item.order_id).first()
            f = db.query(OSFulfillment).filter_by(order_item_id=item.id).first()
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item.id).first()
            claim = bool(order and (order.platform, order.external_order_id, item.external_item_id) in active_claim_keys)
            delayed = bool(ops and ops.shipment_deadline and ops.shipment_deadline < now and item.status not in {"shipped", "completed", "cancelled"})
            invoice_pending = bool(f and f.status in {"ordered", "shipping"} and not f.invoice_registered)
            metrics["total"] += 1
            metrics["unmatched"] += int(item.product_id is None)
            metrics["held"] += int(bool(ops and ops.shipment_hold))
            metrics["delayed"] += int(delayed)
            metrics["claims"] += int(claim)
            metrics["invoice_pending"] += int(invoice_pending)
            metrics["exceptions"] += int(bool(item.exception_code))
            rows.append({
                "order_item_id": item.id,
                "platform": order.platform if order else "",
                "order_no": order.external_order_id if order else "",
                "external_item_id": item.external_item_id,
                "product_name": item.product_name,
                "quantity": item.quantity,
                "sale_amount_krw": int(item.unit_sale_price_krw or 0) * int(item.quantity or 0),
                "product_id": item.product_id,
                "variant_id": item.variant_id,
                "supplier_offer_id": item.supplier_offer_id,
                "item_status": item.status,
                "exception_code": item.exception_code,
                "shipment_hold": bool(ops and ops.shipment_hold),
                "hold_reason": ops.hold_reason if ops else "",
                "shipment_deadline": ops.shipment_deadline if ops else None,
                "delayed": delayed,
                "claim_active": claim,
                "supplier_code": f.supplier_code if f else "",
                "supplier_order_id": f.supplier_order_id if f else "",
                "fulfillment_status": f.status if f else "",
                "delivery_company": f.delivery_company if f else "",
                "tracking_number": f.tracking_number if f else "",
                "invoice_registered": bool(f and f.invoice_registered),
            })
        claims = db.query(OSOrderClaim).order_by(OSOrderClaim.updated_at.desc()).limit(200).all()
        rules = db.query(OSProductMatchRule).order_by(OSProductMatchRule.priority.asc(), OSProductMatchRule.id.desc()).limit(500).all()
        return {
            "metrics": metrics,
            "rows": rows,
            "claims": [{"id": x.id, "platform": x.platform, "claim_id": x.external_claim_id, "order_no": x.external_order_id, "item_id": x.external_item_id, "type": x.claim_type, "status": x.status, "reason": x.reason, "updated_at": x.updated_at} for x in claims],
            "rules": [{"id": x.id, "platform": x.platform, "external_product_id": x.external_product_id, "external_item_id": x.external_item_id, "product_id": x.product_id, "variant_id": x.variant_id, "supplier_offer_id": x.supplier_offer_id, "enabled": x.enabled, "priority": x.priority, "note": x.note} for x in rules],
        }


def build_supplier_order_csv(order_item_ids: list[int]) -> str:
    """Create a supplier handoff CSV for suppliers without a verified order API."""
    ensure_os_schema()
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["판매채널", "주문번호", "외부품목ID", "상품명", "수량", "수취인", "연락처", "주소", "배송메모", "공급처", "공급상품ID", "공급옵션ID", "예상공급가", "예상배송비"])
    writer.writeheader()
    with get_db() as db:
        for raw_id in order_item_ids:
            item = db.query(OSSalesOrderItem).filter_by(id=int(raw_id)).first()
            if not item:
                continue
            order = db.query(OSSalesOrder).filter_by(id=item.order_id).first()
            offer = db.query(OSSupplierOffer).filter_by(id=item.supplier_offer_id).first() if item.supplier_offer_id else None
            writer.writerow({
                "판매채널": order.platform if order else "",
                "주문번호": order.external_order_id if order else "",
                "외부품목ID": item.external_item_id,
                "상품명": item.product_name,
                "수량": item.quantity,
                "수취인": order.receiver_name if order else "",
                "연락처": order.receiver_phone if order else "",
                "주소": order.shipping_address if order else "",
                "배송메모": order.shipping_message if order else "",
                "공급처": "",
                "공급상품ID": offer.supplier_product_id if offer else "",
                "공급옵션ID": offer.supplier_variant_id if offer else "",
                "예상공급가": int(offer.supply_price_krw or 0) * int(item.quantity or 1) if offer else 0,
                "예상배송비": int(offer.shipping_fee_krw or 0) if offer else 0,
            })
    return out.getvalue()
