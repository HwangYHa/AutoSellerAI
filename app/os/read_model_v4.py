"""Tenant-scoped Commerce OS v4 read model for web/API clients."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.models import (
    OSApprovalRequest,
    OSBackgroundTask,
    OSListing,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent, OSTenant
from app.os.schema import ensure_os_schema


def require_active_tenant(tenant_id: int) -> OSTenant:
    ensure_os_schema()
    with get_db() as db:
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant is None:
            raise LookupError("tenant not found")
        if tenant.status != "active":
            raise PermissionError(f"tenant is not active: {tenant.status}")
        db.expunge(tenant)
        return tenant


def overview(tenant_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        product_count = db.query(OSProduct).filter(
            OSProduct.tenant_id == tid,
            OSProduct.status != "archived",
        ).count()
        listing_count = db.query(OSListing).filter(
            OSListing.tenant_id == tid,
            OSListing.status == "active",
        ).count()
        open_orders = db.query(OSSalesOrder).filter(
            OSSalesOrder.tenant_id == tid,
            OSSalesOrder.status.notin_(["completed", "cancelled"]),
        ).count()
        revenue = int(
            db.query(func.coalesce(func.sum(OSSettlementLine.gross_revenue_krw), 0))
            .filter(OSSettlementLine.tenant_id == tid)
            .scalar()
            or 0
        )
        profit = int(
            db.query(func.coalesce(func.sum(OSSettlementLine.net_profit_krw), 0))
            .filter(OSSettlementLine.tenant_id == tid)
            .scalar()
            or 0
        )
        pending_approvals = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == tid,
            OSApprovalRequest.status == "pending",
        ).count()
        failed_tasks = db.query(OSBackgroundTask).filter(
            OSBackgroundTask.tenant_id == tid,
            OSBackgroundTask.status.in_(["failed", "orphaned"]),
        ).count()
        pending_outbox = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tid,
            OSOutboxEvent.status.in_(["pending", "retry", "processing"]),
        ).count()

        return {
            "metrics": {
                "products": product_count,
                "active_listings": listing_count,
                "open_orders": open_orders,
                "revenue_krw": revenue,
                "profit_krw": profit,
            },
            "attention": {
                "pending_approvals": pending_approvals,
                "failed_tasks": failed_tasks,
                "pending_outbox": pending_outbox,
            },
        }


def products(
    tenant_id: int,
    *,
    status: str = "",
    keyword: str = "",
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        query = db.query(OSProduct).filter(OSProduct.tenant_id == tid)
        if status:
            query = query.filter(OSProduct.status == status)
        token = str(keyword or "").strip()
        if token:
            like = f"%{token}%"
            query = query.filter(
                (OSProduct.name.ilike(like))
                | (OSProduct.sku.ilike(like))
                | (OSProduct.brand.ilike(like))
            )
        rows = (
            query.order_by(OSProduct.updated_at.desc(), OSProduct.id.desc())
            .offset(max(0, int(offset)))
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        result: list[dict[str, Any]] = []
        for product in rows:
            listings = db.query(OSListing).filter(
                OSListing.tenant_id == tid,
                OSListing.product_id == product.id,
            ).all()
            result.append({
                "id": int(product.id),
                "sku": product.sku,
                "name": product.name,
                "brand": product.brand,
                "category": product.category,
                "status": product.status,
                "product_type": product.product_type,
                "channels": sorted({
                    row.platform
                    for row in listings
                    if row.status == "active"
                }),
                "listing_count": len(listings),
                "updated_at": product.updated_at,
            })
        return result


def orders(
    tenant_id: int,
    *,
    status: str = "",
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        query = db.query(OSSalesOrder).filter(OSSalesOrder.tenant_id == tid)
        if status:
            query = query.filter(OSSalesOrder.status == status)
        rows = (
            query.order_by(OSSalesOrder.ordered_at.desc(), OSSalesOrder.id.desc())
            .offset(max(0, int(offset)))
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        result: list[dict[str, Any]] = []
        for order in rows:
            items = db.query(OSSalesOrderItem).filter_by(order_id=order.id).all()
            result.append({
                "id": int(order.id),
                "platform": order.platform,
                "account_key": order.account_key,
                "external_order_id": order.external_order_id,
                "status": order.status,
                "receiver_name": order.receiver_name,
                "item_count": len(items),
                "exception_count": sum(
                    1 for item in items
                    if item.status == "exception" and item.exception_code
                ),
                "amount_krw": sum(
                    int(item.unit_sale_price_krw or 0) * int(item.quantity or 0)
                    for item in items
                ),
                "ordered_at": order.ordered_at,
            })
        return result


def approvals(
    tenant_id: int,
    *,
    status: str = "pending",
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        query = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == int(tenant_id),
        )
        status_code = str(status or "pending").strip().lower()
        if status_code == "actionable":
            query = query.filter(OSApprovalRequest.status.in_(["pending", "approved"]))
        elif status_code != "all":
            query = query.filter(OSApprovalRequest.status == status_code)

        rows = (
            query
            .order_by(OSApprovalRequest.requested_at.asc(), OSApprovalRequest.id.asc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "action_type": row.action_type,
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "summary": row.summary,
            "risk_level": row.risk_level,
            "status": row.status,
            "requested_by": row.requested_by,
            "decided_by": row.decided_by,
            "requested_at": row.requested_at,
            "decided_at": row.decided_at,
            "expires_at": row.expires_at,
        } for row in rows]


def jobs(tenant_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSBackgroundTask)
            .filter(OSBackgroundTask.tenant_id == int(tenant_id))
            .order_by(OSBackgroundTask.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "task_type": row.task_type,
            "queue": row.queue_name,
            "status": row.status,
            "progress_pct": int(row.progress_pct or 0),
            "error": row.error,
            "created_at": row.created_at,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        } for row in rows]


def outbox_events(tenant_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSOutboxEvent)
            .filter(OSOutboxEvent.tenant_id == int(tenant_id))
            .order_by(OSOutboxEvent.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "event_type": row.event_type,
            "aggregate_type": row.aggregate_type,
            "aggregate_id": row.aggregate_id,
            "status": row.status,
            "attempts": int(row.attempts or 0),
            "max_attempts": int(row.max_attempts or 0),
            "last_error": row.last_error,
            "created_at": row.created_at,
            "processed_at": row.processed_at,
        } for row in rows]


def transitions(
    tenant_id: int,
    *,
    entity_type: str = "",
    entity_id: str = "",
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        query = db.query(OSStateTransitionEvent).filter(
            OSStateTransitionEvent.tenant_id == int(tenant_id)
        )
        if entity_type:
            query = query.filter(OSStateTransitionEvent.entity_type == entity_type)
        if entity_id:
            query = query.filter(OSStateTransitionEvent.entity_id == str(entity_id))
        rows = (
            query.order_by(OSStateTransitionEvent.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "entity_type": row.entity_type,
            "entity_id": row.entity_id,
            "from_state": row.from_state,
            "to_state": row.to_state,
            "reason": row.reason,
            "actor": row.actor,
            "created_at": row.created_at,
        } for row in rows]
