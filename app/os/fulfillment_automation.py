"""End-to-end order fulfillment automation.

Pipeline:
marketplace order -> Seller OS order item -> verified supplier offer -> policy gate ->
verified supplier driver -> supplier order/payment -> tracking poll -> marketplace dispatch.

The engine never invents a supplier order capability. Automatic purchase is only
allowed when the operator explicitly enables it and the supplier has a verified
SupplierOrderPort registered in app.os.drivers.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.config import get_settings
from app.db import get_db
from app.os.approvals import decide_approval, request_approval
from app.os.commands import stage_command
from app.os.drivers import get_supplier_order_driver, supplier_driver_status
from app.os.models import OSApprovalRequest, OSFulfillment, OSProductVariant, OSSalesOrder, OSSalesOrderItem
from app.os.domain_events import stage_workflow_event
from app.os.fulfillment_modes import release_cancelled_internal_reservations
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema
from app.os.state import (
    FULFILLMENT_STATES,
    ORDER_ITEM_STATES,
    ORDER_STATES,
    transition_status,
    transition_to_reachable_status,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AutoPurchasePolicyResult:
    allowed: bool
    code: str
    reason: str
    sale_amount_krw: int = 0
    expected_cost_krw: int = 0
    expected_profit_krw: int = 0
    margin_pct: float = 0.0


def _json(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _supplier_allowlist() -> set[str]:
    raw = str(get_settings().fulfillment_supplier_allowlist or "")
    return {x.strip().lower() for x in raw.split(",") if x.strip()}


def evaluate_auto_purchase_policy(approval_id: int) -> AutoPurchasePolicyResult:
    """Evaluate whether a pending supplier order may be auto-approved and paid."""
    settings = get_settings()
    if not settings.fulfillment_auto_purchase_enabled:
        return AutoPurchasePolicyResult(False, "AUTO_PURCHASE_DISABLED", "자동발주/결제가 비활성화되어 있습니다.")

    ensure_os_schema()
    with get_db() as db:
        approval = db.query(OSApprovalRequest).filter_by(id=int(approval_id)).first()
        if not approval or approval.action_type != "supplier.order":
            return AutoPurchasePolicyResult(False, "INVALID_APPROVAL", "공급처 발주 승인 요청이 아닙니다.")
        if approval.status not in {"pending", "approved"}:
            return AutoPurchasePolicyResult(False, "APPROVAL_NOT_PENDING", f"현재 승인 상태: {approval.status}")

        payload = _json(approval.payload_json)
        fulfillment = db.query(OSFulfillment).filter_by(id=int(payload.get("fulfillment_id") or 0)).first()
        if not fulfillment:
            return AutoPurchasePolicyResult(False, "FULFILLMENT_MISSING", "Fulfillment를 찾을 수 없습니다.")
        item = db.query(OSSalesOrderItem).filter_by(id=fulfillment.order_item_id).first()
        order = db.query(OSSalesOrder).filter_by(id=item.order_id).first() if item else None
        if not item or not order:
            return AutoPurchasePolicyResult(False, "ORDER_MISSING", "주문 또는 주문 품목을 찾을 수 없습니다.")

        if not order.receiver_name or not order.receiver_phone or not order.shipping_address:
            return AutoPurchasePolicyResult(False, "RECEIVER_INCOMPLETE", "수령인 이름/전화번호/배송지가 완전하지 않습니다.")

        supplier_code = str(payload.get("supplier_code") or fulfillment.supplier_code or "").strip().lower()
        driver_state = supplier_driver_status(supplier_code)
        if not driver_state.get("verified") or not driver_state.get("can_create_order"):
            return AutoPurchasePolicyResult(
                False,
                "DRIVER_NOT_READY",
                f"{supplier_code or '공급처'} 실제 발주/결제 드라이버가 검증 완료 상태가 아닙니다.",
            )

        allowlist = _supplier_allowlist()
        if allowlist and supplier_code not in allowlist:
            return AutoPurchasePolicyResult(False, "SUPPLIER_NOT_ALLOWED", f"자동발주 허용 공급처가 아닙니다: {supplier_code}")

        quantity = max(1, int(item.quantity or 1))
        sale_amount = max(0, int(item.unit_sale_price_krw or 0)) * quantity
        expected_cost = int(payload.get("expected_supply_cost_krw") or 0) + int(payload.get("expected_shipping_cost_krw") or 0)
        profit = sale_amount - expected_cost
        margin = (profit / sale_amount) if sale_amount > 0 else -1.0

        if expected_cost <= 0:
            return AutoPurchasePolicyResult(False, "COST_UNKNOWN", "예상 공급가/배송비가 확인되지 않았습니다.", sale_amount, expected_cost, profit, margin)
        if expected_cost > int(settings.fulfillment_max_order_krw):
            return AutoPurchasePolicyResult(
                False,
                "ORDER_LIMIT_EXCEEDED",
                f"자동발주 한도 초과: {expected_cost:,}원 > {int(settings.fulfillment_max_order_krw):,}원",
                sale_amount, expected_cost, profit, margin,
            )
        if profit < int(settings.fulfillment_min_profit_krw):
            return AutoPurchasePolicyResult(
                False,
                "MIN_PROFIT_NOT_MET",
                f"예상 이익 부족: {profit:,}원",
                sale_amount, expected_cost, profit, margin,
            )
        if margin < float(settings.fulfillment_min_margin_pct):
            return AutoPurchasePolicyResult(
                False,
                "MIN_MARGIN_NOT_MET",
                f"예상 마진율 부족: {margin:.1%}",
                sale_amount, expected_cost, profit, margin,
            )

        return AutoPurchasePolicyResult(
            True,
            "OK",
            "자동발주 정책 통과",
            sale_amount,
            expected_cost,
            profit,
            margin,
        )


def _queue_supplier_order(approval_id: int, fulfillment_id: int) -> dict[str, Any]:
    from app.os.operations import approve_fulfillment_state
    from app.os.tasks import enqueue_task

    decided = decide_approval(approval_id, approve=True, actor="auto-fulfillment-policy")
    if not decided.get("ok") and "이미 처리" not in str(decided.get("error") or ""):
        return {"ok": False, "error": decided.get("error") or "자동 승인 실패"}

    state = approve_fulfillment_state(approval_id)
    if not state.get("ok"):
        return {"ok": False, "error": state.get("error") or "Fulfillment 승인 상태 전이 실패"}

    queued = enqueue_task(
        "supplier_order",
        {"approval_id": int(approval_id)},
        queue_name="dangerous",
        dedupe_key=f"supplier_order:{int(fulfillment_id)}",
    )
    return {"ok": bool(queued.get("ok")), "approval_id": approval_id, "fulfillment_id": fulfillment_id, "task": queued}


def process_new_order_items(limit: int | None = None) -> dict[str, Any]:
    """Create fulfillment approvals and auto-queue eligible purchases."""
    settings = get_settings()
    max_items = max(1, int(limit or settings.fulfillment_max_items_per_cycle))
    ensure_os_schema()

    with get_db() as db:
        work_items = [
            (int(item.id), int(order.tenant_id or 1))
            for item, order in (
                db.query(OSSalesOrderItem, OSSalesOrder)
                .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
                .filter(OSSalesOrderItem.status.in_(["new", "exception", "ready"]))
                .order_by(OSSalesOrderItem.id.asc())
                .limit(max_items)
                .all()
            )
        ]

    stats: dict[str, Any] = {
        "scanned": len(work_items),
        "approval_ready": 0,
        "auto_queued": 0,
        "internal_ready": 0,
        "manual_or_blocked": 0,
        "errors": 0,
        "details": [],
    }

    from app.os.operations import request_order_fulfillment

    for item_id, item_tenant_id in work_items:
        try:
            requested = request_order_fulfillment(
                item_id,
                actor="auto-fulfillment",
                tenant_id=item_tenant_id,
            )
            if not requested.get("ok"):
                stats["manual_or_blocked"] += 1
                stats["details"].append({"order_item_id": item_id, "status": "blocked", "error": requested.get("error"), "code": requested.get("code")})
                continue
            if requested.get("already_ordered") or requested.get("already_prepared"):
                continue
            if requested.get("requires_supplier_order") is False:
                stats["internal_ready"] += 1
                stats["details"].append({
                    "order_item_id": item_id,
                    "fulfillment_id": requested.get("fulfillment_id"),
                    "status": "internal_ready",
                    "fulfillment_mode": requested.get("fulfillment_mode"),
                    "supply_cost_known": requested.get("supply_cost_known"),
                    "shipping_cost_known": requested.get("shipping_cost_known"),
                    "inventory_reserved_qty": requested.get("inventory_reserved_qty", 0),
                })
                continue
            approval_id = int(requested.get("approval_id") or 0)
            fulfillment_id = int(requested.get("fulfillment_id") or 0)
            if approval_id <= 0 or fulfillment_id <= 0:
                stats["errors"] += 1
                stats["details"].append({"order_item_id": item_id, "status": "error", "error": "approval/fulfillment id missing"})
                continue
            stats["approval_ready"] += 1

            policy = evaluate_auto_purchase_policy(approval_id)
            if not policy.allowed:
                stats["manual_or_blocked"] += 1
                stats["details"].append({
                    "order_item_id": item_id,
                    "fulfillment_id": fulfillment_id,
                    "approval_id": approval_id,
                    "status": "pending_manual",
                    "policy_code": policy.code,
                    "reason": policy.reason,
                    "expected_cost_krw": policy.expected_cost_krw,
                    "expected_profit_krw": policy.expected_profit_krw,
                })
                continue

            queued = _queue_supplier_order(approval_id, fulfillment_id)
            if queued.get("ok"):
                stats["auto_queued"] += 1
                stats["details"].append({
                    "order_item_id": item_id,
                    "fulfillment_id": fulfillment_id,
                    "approval_id": approval_id,
                    "status": "auto_queued",
                    "expected_cost_krw": policy.expected_cost_krw,
                    "expected_profit_krw": policy.expected_profit_krw,
                    "margin_pct": policy.margin_pct,
                })
            else:
                stats["errors"] += 1
                stats["details"].append({"order_item_id": item_id, "status": "queue_failed", "error": queued.get("error")})
        except Exception as exc:
            logger.exception("auto fulfillment item failed order_item_id=%s", item_id)
            stats["errors"] += 1
            stats["details"].append({"order_item_id": item_id, "status": "error", "error": f"{type(exc).__name__}: {exc}"})

    return stats


def _stage_marketplace_tracking_command(
    order: OSSalesOrder,
    item: OSSalesOrderItem,
    fulfillment: OSFulfillment,
) -> dict[str, Any]:
    """Create a canonical approval + durable tracking command, never a direct API call."""
    platform = str(order.platform or "").strip().lower()
    delivery_company = str(fulfillment.delivery_company or "").strip()
    tracking_number = str(fulfillment.tracking_number or "").strip()
    if not delivery_company or not tracking_number:
        return {"ok": False, "error": "택배사 또는 송장번호가 없습니다."}

    tenant_id = int(order.tenant_id or 1)
    payload = {
        "platform": platform,
        "account_key": str(order.account_key or "default"),
        "external_order_id": str(order.external_order_id or ""),
        "external_order_item_id": str(item.external_item_id or ""),
        "delivery_company": delivery_company,
        "tracking_number": tracking_number,
        "fulfillment_id": int(fulfillment.id),
        "order_item_id": int(item.id),
        "order_id": int(order.id),
    }
    event_key = (
        f"marketplace.tracking.register:fulfillment:{int(fulfillment.id)}:"
        f"{tracking_number}"
    )

    # A previously staged command is the idempotency boundary for poll loops.
    with get_db() as db:
        existing = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tenant_id,
            OSOutboxEvent.event_key == event_key,
        ).first()
        if existing is not None:
            return {
                "ok": existing.status != "dead",
                "reused": True,
                "outbox_event_id": int(existing.id),
                "status": str(existing.status),
                "event_key": event_key,
                "error": str(existing.last_error or "") if existing.status == "dead" else "",
            }

    approval = request_approval(
        tenant_id=tenant_id,
        action_type="marketplace.tracking.register",
        entity_type="fulfillment",
        entity_id=int(fulfillment.id),
        payload=payload,
        summary=(
            f"{platform} 송장 등록 · 주문 {order.external_order_id} · "
            f"{delivery_company} {tracking_number}"
        ),
        risk_level="medium",
        requested_by="auto-tracking-policy",
        ttl_minutes=180,
    )
    approval_id = int(approval["approval_id"])
    if str(approval.get("status")) == "pending":
        decided = decide_approval(
            approval_id,
            approve=True,
            actor="auto-tracking-policy",
            tenant_id=tenant_id,
        )
        if not decided.get("ok"):
            return {
                "ok": False,
                "approval_id": approval_id,
                "error": decided.get("error") or "송장 자동승인 실패",
            }

    command = stage_command(
        tenant_id=tenant_id,
        event_type="marketplace.tracking.register",
        aggregate_type="fulfillment",
        aggregate_id=int(fulfillment.id),
        payload={"approval_id": approval_id, **payload},
        event_key=event_key,
    )
    return {
        **command,
        "approval_id": approval_id,
        "reused": bool(command.get("status") != "pending"),
    }


def finalize_marketplace_tracking_registration(
    *,
    tenant_id: int,
    fulfillment_id: int,
    operation_id: int | None = None,
    actor: str = "worker",
) -> dict[str, Any]:
    """Commit local shipment state only after the marketplace command succeeds."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        fulfillment = db.query(OSFulfillment).filter_by(id=int(fulfillment_id)).first()
        if fulfillment is None:
            raise LookupError("Fulfillment를 찾을 수 없습니다.")
        item = db.query(OSSalesOrderItem).filter_by(id=int(fulfillment.order_item_id)).first()
        order = db.query(OSSalesOrder).filter_by(id=int(item.order_id)).first() if item else None
        if item is None or order is None or int(order.tenant_id or 1) != tid:
            raise LookupError("Tenant에 속한 주문/주문품목을 찾을 수 없습니다.")

        changed = False
        if not fulfillment.invoice_registered:
            fulfillment.invoice_registered = True
            changed = True

        if fulfillment.status in {"ordered", "shipping"}:
            transition_to_reachable_status(
                db,
                fulfillment,
                FULFILLMENT_STATES,
                "shipped",
                entity_type="fulfillment",
                actor=actor,
                reason="marketplace tracking registration succeeded",
                metadata={
                    "operation_id": operation_id,
                    "tracking_number": fulfillment.tracking_number,
                },
            )
            changed = True
        fulfillment.shipped_at = fulfillment.shipped_at or datetime.utcnow()

        if (
            str(fulfillment.fulfillment_mode or "dropship") == "stocked"
            and not bool(fulfillment.inventory_committed)
            and int(fulfillment.inventory_reserved_qty or 0) > 0
        ):
            reserved = int(fulfillment.inventory_reserved_qty or 0)
            variant = db.get(OSProductVariant, int(item.variant_id or 0)) if item.variant_id else None
            if (
                variant is not None
                and bool(variant.fulfillment_stock_known)
                and variant.fulfillment_stock_qty is not None
                and int(variant.fulfillment_stock_qty) >= reserved
                and int(variant.fulfillment_reserved_qty or 0) >= reserved
            ):
                variant.fulfillment_stock_qty = int(variant.fulfillment_stock_qty) - reserved
                variant.fulfillment_reserved_qty = max(
                    0,
                    int(variant.fulfillment_reserved_qty or 0) - reserved,
                )
                fulfillment.inventory_reserved_qty = 0
                fulfillment.inventory_committed = True
            else:
                fulfillment.failure_code = "INTERNAL_INVENTORY_COMMIT_MISMATCH"
                fulfillment.failure_message = (
                    "자체재고 예약과 실제 재고 상태가 일치하지 않아 재고 차감을 확정하지 못했습니다."
                )

        if item.status in {"approved", "ordered"}:
            transition_to_reachable_status(
                db,
                item,
                ORDER_ITEM_STATES,
                "shipped",
                entity_type="order_item",
                actor=actor,
                reason="marketplace tracking registration succeeded",
                metadata={"fulfillment_id": int(fulfillment.id), "operation_id": operation_id},
            )
            changed = True

        sibling_statuses = [
            str(row.status or "")
            for row in db.query(OSSalesOrderItem).filter(
                OSSalesOrderItem.order_id == int(order.id)
            ).all()
        ]
        active_siblings = [status for status in sibling_statuses if status != "cancelled"]
        if active_siblings and all(status in {"shipped", "completed"} for status in active_siblings):
            if order.status not in {"shipped", "completed", "cancelled"}:
                transition_to_reachable_status(
                    db,
                    order,
                    ORDER_STATES,
                    "shipped",
                    entity_type="order",
                    actor=actor,
                    reason="all active order items have marketplace tracking",
                    metadata={"fulfillment_id": int(fulfillment.id), "operation_id": operation_id},
                )
                changed = True

        stage_workflow_event(
            db,
            tenant_id=tid,
            workflow_event_type="tracking.registered",
            aggregate_type="fulfillment",
            aggregate_id=int(fulfillment.id),
            facts={
                "fulfillment_id": int(fulfillment.id),
                "order_id": int(order.id),
                "order_item_id": int(item.id),
                "platform": str(order.platform or ""),
                "external_order_id": str(order.external_order_id or ""),
                "external_order_item_id": str(item.external_item_id or ""),
                "delivery_company": str(fulfillment.delivery_company or ""),
                "tracking_number": str(fulfillment.tracking_number or ""),
                "operation_id": operation_id,
            },
            event_key=(
                f"workflow:tracking-registered:{int(fulfillment.id)}:"
                f"{str(fulfillment.tracking_number or '')}"
            ),
        )
        db.commit()
        return {
            "ok": True,
            "tenant_id": tid,
            "fulfillment_id": int(fulfillment.id),
            "order_item_id": int(item.id),
            "order_id": int(order.id),
            "invoice_registered": bool(fulfillment.invoice_registered),
            "fulfillment_status": str(fulfillment.status or ""),
            "item_status": str(item.status or ""),
            "order_status": str(order.status or ""),
            "changed": changed,
        }


def sync_supplier_tracking(limit: int | None = None) -> dict[str, Any]:
    """Poll supplier tracking and stage durable marketplace tracking commands."""
    settings = get_settings()
    if not settings.fulfillment_auto_tracking_enabled:
        return {
            "enabled": False,
            "checked": 0,
            "tracking_found": 0,
            "marketplace_queued": 0,
            "marketplace_updated": 0,
            "errors": 0,
        }

    max_items = max(1, int(limit or settings.fulfillment_max_items_per_cycle))
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSFulfillment)
            .filter(
                OSFulfillment.status.in_(["ordered", "shipping"]),
                OSFulfillment.fulfillment_mode == "dropship",
                OSFulfillment.supplier_order_id != "",
            )
            .order_by(OSFulfillment.id.asc())
            .limit(max_items)
            .all()
        )
        ids = [int(x.id) for x in rows]

    stats: dict[str, Any] = {
        "enabled": True,
        "checked": 0,
        "tracking_found": 0,
        "marketplace_queued": 0,
        # Kept for compatibility: completion now happens asynchronously in the worker.
        "marketplace_updated": 0,
        "errors": 0,
        "details": [],
    }

    for fulfillment_id in ids:
        try:
            with get_db() as db:
                fulfillment = db.query(OSFulfillment).filter_by(id=fulfillment_id).first()
                if not fulfillment:
                    continue
                item = db.query(OSSalesOrderItem).filter_by(id=fulfillment.order_item_id).first()
                order = db.query(OSSalesOrder).filter_by(id=item.order_id).first() if item else None
                if not item or not order:
                    continue
                supplier_code = str(fulfillment.supplier_code or "").strip().lower()
                supplier_order_id = str(fulfillment.supplier_order_id or "").strip()
                already_registered = bool(fulfillment.invoice_registered)

            if already_registered:
                continue

            driver = get_supplier_order_driver(supplier_code, require_verified=True)
            if not driver:
                stats["errors"] += 1
                stats["details"].append({
                    "fulfillment_id": fulfillment_id,
                    "status": "driver_not_ready",
                    "supplier": supplier_code,
                })
                continue

            stats["checked"] += 1
            tracking = driver.get_tracking(supplier_order_id)
            if not tracking.ok:
                stats["errors"] += 1
                stats["details"].append({
                    "fulfillment_id": fulfillment_id,
                    "status": "tracking_error",
                    "error": tracking.error,
                })
                continue

            if not tracking.tracking_number:
                if str(tracking.status or "").lower() in {"shipping", "in_transit"}:
                    with get_db() as db:
                        row = db.query(OSFulfillment).filter_by(id=fulfillment_id).first()
                        if row and row.status == "ordered":
                            transition_status(
                                db,
                                row,
                                FULFILLMENT_STATES,
                                "shipping",
                                entity_type="fulfillment",
                                actor="supplier-tracking-poll",
                                reason="supplier reports shipment in transit",
                                metadata={"supplier_order_id": supplier_order_id},
                            )
                            db.commit()
                continue

            stats["tracking_found"] += 1
            with get_db() as db:
                fulfillment = db.query(OSFulfillment).filter_by(id=fulfillment_id).first()
                item = db.query(OSSalesOrderItem).filter_by(id=fulfillment.order_item_id).first() if fulfillment else None
                order = db.query(OSSalesOrder).filter_by(id=item.order_id).first() if item else None
                if not fulfillment or not item or not order:
                    continue

                fulfillment.delivery_company = str(
                    tracking.delivery_company or fulfillment.delivery_company or ""
                )
                fulfillment.tracking_number = str(tracking.tracking_number)
                if fulfillment.status == "ordered":
                    transition_status(
                        db,
                        fulfillment,
                        FULFILLMENT_STATES,
                        "shipping",
                        entity_type="fulfillment",
                        actor="supplier-tracking-poll",
                        reason="supplier tracking number observed",
                        metadata={
                            "supplier_order_id": supplier_order_id,
                            "tracking_number": str(tracking.tracking_number),
                        },
                    )
                db.commit()

            with get_db() as db:
                fulfillment = db.query(OSFulfillment).filter_by(id=fulfillment_id).first()
                item = db.query(OSSalesOrderItem).filter_by(id=fulfillment.order_item_id).first() if fulfillment else None
                order = db.query(OSSalesOrder).filter_by(id=item.order_id).first() if item else None
                if not fulfillment or not item or not order:
                    continue
                staged = _stage_marketplace_tracking_command(order, item, fulfillment)

            if not staged.get("ok"):
                stats["errors"] += 1
                stats["details"].append({
                    "fulfillment_id": fulfillment_id,
                    "status": "marketplace_command_failed",
                    "error": staged.get("error"),
                })
                continue

            stats["marketplace_queued"] += int(not staged.get("reused", False))
            stats["details"].append({
                "fulfillment_id": fulfillment_id,
                "status": "marketplace_command_staged",
                "tracking_number": str(tracking.tracking_number),
                "approval_id": staged.get("approval_id"),
                "outbox_event_id": staged.get("outbox_event_id"),
                "reused": bool(staged.get("reused")),
            })
        except Exception as exc:
            logger.exception("tracking sync failed fulfillment_id=%s", fulfillment_id)
            stats["errors"] += 1
            stats["details"].append({
                "fulfillment_id": fulfillment_id,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
            })

    return stats


def register_non_dropship_tracking(
    *,
    tenant_id: int,
    fulfillment_id: int,
    delivery_company: str,
    tracking_number: str,
) -> dict[str, Any]:
    """Persist operator-provided tracking, then stage the normal dangerous command."""
    company = str(delivery_company or "").strip()
    tracking = str(tracking_number or "").strip()
    if not company or not tracking:
        raise ValueError("택배사와 송장번호가 모두 필요합니다.")

    ensure_os_schema()
    with get_db() as db:
        fulfillment = db.get(OSFulfillment, int(fulfillment_id))
        if fulfillment is None:
            raise LookupError("Fulfillment를 찾을 수 없습니다.")
        item = db.get(OSSalesOrderItem, int(fulfillment.order_item_id))
        order = db.get(OSSalesOrder, int(item.order_id)) if item else None
        if item is None or order is None or int(order.tenant_id or 1) != int(tenant_id):
            raise LookupError("Tenant에 속한 주문을 찾을 수 없습니다.")
        if str(fulfillment.fulfillment_mode or "dropship") == "dropship":
            raise ValueError("위탁 상품 송장은 공급처 tracking sync 경로를 사용해야 합니다.")
        if fulfillment.status not in {"ordered", "shipping", "shipped"}:
            raise ValueError(f"현재 이행 상태에서는 송장을 등록할 수 없습니다: {fulfillment.status}")

        fulfillment.delivery_company = company[:80]
        fulfillment.tracking_number = tracking[:140]
        if fulfillment.status == "ordered":
            transition_to_reachable_status(
                db,
                fulfillment,
                FULFILLMENT_STATES,
                "shipping",
                entity_type="fulfillment",
                actor="operator",
                reason="internal fulfillment tracking captured",
                metadata={"tracking_number": tracking},
            )
        db.commit()

    with get_db() as db:
        fulfillment = db.get(OSFulfillment, int(fulfillment_id))
        item = db.get(OSSalesOrderItem, int(fulfillment.order_item_id)) if fulfillment else None
        order = db.get(OSSalesOrder, int(item.order_id)) if item else None
        if not fulfillment or not item or not order:
            raise LookupError("송장 등록 대상 주문을 다시 찾을 수 없습니다.")
        staged = _stage_marketplace_tracking_command(order, item, fulfillment)
    return {
        **staged,
        "fulfillment_id": int(fulfillment_id),
        "fulfillment_mode": str(fulfillment.fulfillment_mode or ""),
        "delivery_company": company,
        "tracking_number": tracking,
    }


def run_fulfillment_cycle(limit: int | None = None) -> dict[str, Any]:
    """Run one complete automatic fulfillment iteration."""
    return {
        "purchase": process_new_order_items(limit=limit),
        "tracking": sync_supplier_tracking(limit=limit),
        "internal_inventory": release_cancelled_internal_reservations(tenant_id=1),
    }
