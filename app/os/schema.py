"""Seller OS v3 schema bootstrap and structural health checks."""
from __future__ import annotations

from typing import Any

from app.db import Base, _get_engine, get_db
import app.os.saas_models  # noqa: F401  # tenant/account/outbox foundation
import app.os.automation_models  # noqa: F401  # workflow and AI operations
import app.os.models  # noqa: F401  # register canonical tables on shared metadata
import app.os.quality_models  # noqa: F401  # supplier commercial fact verification
import app.os.model_events  # noqa: F401  # register persistence invariants
import app.os.commerce_ops_models  # noqa: F401  # multi-channel operations extensions
import app.os.commerce_automation_models  # noqa: F401  # claims/inquiries/settlement/scheduler/payment
from app.os.models import (
    OSApprovalRequest,
    OSBackgroundTask,
    OSFulfillment,
    OSListing,
    OSOperationExecution,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.saas_models import (
    DEFAULT_TENANT_ID,
    DEFAULT_TENANT_SLUG,
    OSMarketplaceAccount,
    OSOutboxEvent,
    OSSupplierAccount,
    OSUser,
    OSUserSession,
    OSTenant,
    OSTenantUsageDaily,
)


def ensure_os_schema() -> None:
    """Create canonical OS tables and guarantee the backward-compatible owner tenant."""
    tables = [table for name, table in Base.metadata.tables.items() if name.startswith("os_")]
    Base.metadata.create_all(_get_engine(), tables=tables)

    with get_db() as db:
        tenant = db.get(OSTenant, DEFAULT_TENANT_ID)
        if tenant is None:
            tenant = OSTenant(
                id=DEFAULT_TENANT_ID,
                slug=DEFAULT_TENANT_SLUG,
                name="AutoSellerAI Owner",
                status="active",
                plan_code="owner",
                settings_json="{}",
            )
            db.add(tenant)
            db.commit()


def get_os_health() -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        pending_approvals = db.query(OSApprovalRequest).filter_by(status="pending").count()
        failed_operations = db.query(OSOperationExecution).filter_by(status="failed").count()
        failed_tasks = db.query(OSBackgroundTask).filter_by(status="failed").count()
        unlinked_items = db.query(OSSalesOrderItem).filter(OSSalesOrderItem.product_id.is_(None)).count()
        unfulfilled_items = (
            db.query(OSSalesOrderItem)
            .outerjoin(OSFulfillment, OSFulfillment.order_item_id == OSSalesOrderItem.id)
            .filter(
                OSSalesOrderItem.status.notin_(["cancelled", "completed"]),
                OSFulfillment.id.is_(None),
            )
            .count()
        )
        verified_offer_ids = [x.offer_id for x in db.query(OSOfferVerification).all() if x.dropship_order_ready()]
        if verified_offer_ids:
            unverified_offers = db.query(OSSupplierOffer).filter(
                OSSupplierOffer.status == "active",
                OSSupplierOffer.id.notin_(verified_offer_ids),
            ).count()
        else:
            unverified_offers = db.query(OSSupplierOffer).filter_by(status="active").count()
        return {
            "tenants": db.query(OSTenant).count(),
            "users": db.query(OSUser).count(),
            "active_sessions": db.query(OSUserSession).filter(OSUserSession.revoked_at.is_(None)).count(),
            "usage_meter_rows": db.query(OSTenantUsageDaily).count(),
            "marketplace_accounts": db.query(OSMarketplaceAccount).count(),
            "supplier_accounts": db.query(OSSupplierAccount).count(),
            "outbox_pending": db.query(OSOutboxEvent).filter(
                OSOutboxEvent.status.in_(["pending", "retry"])
            ).count(),
            "suppliers": db.query(OSSupplier).count(),
            "products": db.query(OSProduct).count(),
            "variants": db.query(OSProductVariant).count(),
            "offers": db.query(OSSupplierOffer).count(),
            "listings": db.query(OSListing).count(),
            "orders": db.query(OSSalesOrder).count(),
            "order_items": db.query(OSSalesOrderItem).count(),
            "fulfillments": db.query(OSFulfillment).count(),
            "settlements": db.query(OSSettlementLine).count(),
            "pending_approvals": pending_approvals,
            "failed_operations": failed_operations,
            "failed_tasks": failed_tasks,
            "unlinked_order_items": unlinked_items,
            "unfulfilled_order_items": unfulfilled_items,
            "unverified_supplier_offers": unverified_offers,
        }
