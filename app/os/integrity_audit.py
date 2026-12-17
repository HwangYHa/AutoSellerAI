"""Canonical Commerce OS integrity audit for the single-owner control plane."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, text

from app.db import get_db
from app.os.models import (
    OSBackgroundTask,
    OSListing,
    OSOperationExecution,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


_SEQUENCE_TABLES = (
    "os_products",
    "os_product_variants",
    "os_supplier_offers",
    "os_listings",
    "os_listing_variants",
    "os_sales_orders",
    "os_sales_order_items",
    "os_fulfillments",
    "os_settlement_lines",
    "os_settlement_entries",
    "os_learning_signals",
    "os_ad_cost_observations",
    "os_approval_requests",
    "os_operation_executions",
    "os_background_tasks",
    "os_outbox_events",
)


def _sequence_audit(db) -> dict[str, Any]:
    bind = db.get_bind()
    if bind.dialect.name != "postgresql":
        return {
            "supported": False,
            "checked": 0,
            "issues": [],
        }

    issues: list[dict[str, Any]] = []
    checked = 0
    for table_name in _SEQUENCE_TABLES:
        exists = db.execute(
            text(
                "SELECT to_regclass(:table_name) IS NOT NULL"
            ),
            {"table_name": table_name},
        ).scalar()
        if not exists:
            continue

        sequence = db.execute(
            text("SELECT pg_get_serial_sequence(:table_name, 'id')"),
            {"table_name": table_name},
        ).scalar_one_or_none()
        if not sequence:
            continue

        max_id = int(
            db.execute(
                text(f'SELECT COALESCE(MAX(id), 0) FROM "{table_name}"')
            ).scalar_one()
            or 0
        )
        sequence_name = str(sequence).split(".")[-1].strip('"')
        last_value = db.execute(
            text(
                "SELECT last_value FROM pg_sequences "
                "WHERE schemaname = current_schema() AND sequencename = :name"
            ),
            {"name": sequence_name},
        ).scalar_one_or_none()
        checked += 1
        if max_id > 0 and (last_value is None or int(last_value) < max_id):
            issues.append({
                "table": table_name,
                "max_id": max_id,
                "sequence": str(sequence),
                "last_value": int(last_value) if last_value is not None else None,
            })

    return {
        "supported": True,
        "checked": checked,
        "issues": issues,
    }


def commerce_integrity_report(*, tenant_id: int = 1) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    now = datetime.utcnow()
    overdue_before = now - timedelta(minutes=5)
    stale_processing_before = now - timedelta(minutes=15)

    with get_db() as db:
        blank_identity = {
            "products_sku": db.query(OSProduct).filter(
                OSProduct.tenant_id == tid,
                func.trim(OSProduct.sku) == "",
            ).count(),
            "offers_supplier_product_id": (
                db.query(OSSupplierOffer)
                .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
                .filter(
                    OSProduct.tenant_id == tid,
                    func.trim(OSSupplierOffer.supplier_product_id) == "",
                )
                .count()
            ),
            "listings_external_product_id": db.query(OSListing).filter(
                OSListing.tenant_id == tid,
                func.trim(OSListing.external_product_id) == "",
            ).count(),
            "orders_external_order_id": db.query(OSSalesOrder).filter(
                OSSalesOrder.tenant_id == tid,
                func.trim(OSSalesOrder.external_order_id) == "",
            ).count(),
            "items_external_item_id": (
                db.query(OSSalesOrderItem)
                .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
                .filter(
                    OSSalesOrder.tenant_id == tid,
                    func.trim(OSSalesOrderItem.external_item_id) == "",
                )
                .count()
            ),
        }

        unmapped_items = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSalesOrder.tenant_id == tid,
                ~OSSalesOrderItem.status.in_(["cancelled", "completed"]),
                or_(
                    OSSalesOrderItem.product_id.is_(None),
                    OSSalesOrderItem.listing_variant_id.is_(None),
                ),
            )
            .count()
        )

        offer_truth_violations = (
            db.query(OSOfferVerification)
            .join(OSSupplierOffer, OSSupplierOffer.id == OSOfferVerification.offer_id)
            .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
            .filter(
                OSProduct.tenant_id == tid,
                or_(
                    (OSOfferVerification.price_known.is_(True))
                    & (
                        OSSupplierOffer.supply_price_krw.is_(None)
                        | (OSSupplierOffer.supply_price_krw <= 0)
                    ),
                    (OSOfferVerification.shipping_fee_known.is_(True))
                    & OSSupplierOffer.shipping_fee_krw.is_(None),
                    (OSOfferVerification.stock_known.is_(True))
                    & OSSupplierOffer.stock_qty.is_(None),
                    (OSOfferVerification.moq_known.is_(True))
                    & OSSupplierOffer.moq.is_(None),
                    (OSOfferVerification.verification_status == "verified")
                    & (
                        OSOfferVerification.price_known.is_(False)
                        | OSOfferVerification.shipping_fee_known.is_(False)
                        | OSOfferVerification.stock_known.is_(False)
                        | OSOfferVerification.moq_known.is_(False)
                        | OSOfferVerification.variant_identity_verified.is_(False)
                        | OSOfferVerification.online_sale_allowed_known.is_(False)
                        | OSOfferVerification.online_sale_allowed.is_(False)
                        | OSOfferVerification.authenticity_evidence_known.is_(False)
                        | OSOfferVerification.authenticity_evidence_available.is_(False)
                    ),
                ),
            )
            .count()
        )

        settlement_truth_violations = db.query(OSSettlementLine).filter(
            OSSettlementLine.tenant_id == tid,
            OSSettlementLine.is_finalized.is_(True),
            or_(
                OSSettlementLine.settlement_stage != "confirmed",
                OSSettlementLine.finalized_at.is_(None),
                ~OSSettlementLine.ad_cost_attribution_status.in_(["not_run", "attributed"]),
            ),
        ).count()

        outbox_dead = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tid,
            OSOutboxEvent.status == "dead",
        ).count()
        outbox_overdue = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tid,
            OSOutboxEvent.status.in_(["pending", "retry"]),
            OSOutboxEvent.created_at <= overdue_before,
            OSOutboxEvent.available_at <= now,
            or_(
                OSOutboxEvent.next_attempt_at.is_(None),
                OSOutboxEvent.next_attempt_at <= now,
            ),
        ).count()
        outbox_stale_processing = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tid,
            OSOutboxEvent.status == "processing",
            OSOutboxEvent.updated_at <= stale_processing_before,
        ).count()

        missing_correlation = {
            "outbox": db.query(OSOutboxEvent).filter(
                OSOutboxEvent.tenant_id == tid,
                OSOutboxEvent.status.in_(["pending", "retry", "processing", "dead"]),
                func.trim(OSOutboxEvent.correlation_id) == "",
            ).count(),
            "tasks": db.query(OSBackgroundTask).filter(
                OSBackgroundTask.tenant_id == tid,
                OSBackgroundTask.status.in_(["queued", "running", "failed", "orphaned"]),
                func.trim(OSBackgroundTask.correlation_id) == "",
            ).count(),
            "operations": db.query(OSOperationExecution).filter(
                OSOperationExecution.tenant_id == tid,
                func.trim(OSOperationExecution.correlation_id) == "",
            ).count(),
        }

        sequence = _sequence_audit(db)

    issue_count = (
        sum(int(value) for value in blank_identity.values())
        + int(unmapped_items)
        + int(offer_truth_violations)
        + int(settlement_truth_violations)
        + int(outbox_dead)
        + int(outbox_overdue)
        + int(outbox_stale_processing)
        + sum(int(value) for value in missing_correlation.values())
        + len(sequence["issues"])
    )

    return {
        "ok": issue_count == 0,
        "tenant_id": tid,
        "checked_at": now,
        "issue_count": issue_count,
        "blank_identity": blank_identity,
        "unmapped_open_order_items": int(unmapped_items),
        "offer_truth_violations": int(offer_truth_violations),
        "settlement_truth_violations": int(settlement_truth_violations),
        "outbox": {
            "dead": int(outbox_dead),
            "overdue": int(outbox_overdue),
            "stale_processing": int(outbox_stale_processing),
        },
        "missing_correlation": missing_correlation,
        "sequences": sequence,
    }
