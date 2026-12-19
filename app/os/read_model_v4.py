"""Tenant-scoped Commerce OS v4 read model for web/API clients."""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.commerce_ops_models import OSOrderClaim, OSOrderOpsState
from app.os.automation_models import OSAIActionProposal
from app.os.models import (
    OSApprovalRequest,
    OSBackgroundTask,
    OSFulfillment,
    OSListing,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.order_mapping import mapping_assessment
from app.os.quality_models import OSOfferVerification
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
    channel: str = "",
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

        channel_code = str(channel or "").strip().lower()
        if channel_code:
            product_ids_for_channel = (
                db.query(OSListing.product_id)
                .filter(
                    OSListing.tenant_id == tid,
                    func.lower(OSListing.platform) == channel_code,
                )
                .subquery()
            )
            query = query.filter(OSProduct.id.in_(product_ids_for_channel))

        rows = (
            query.order_by(OSProduct.updated_at.desc(), OSProduct.id.desc())
            .offset(max(0, int(offset)))
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        product_ids = [int(row.id) for row in rows]
        if not product_ids:
            return []

        listing_rows = (
            db.query(OSListing)
            .filter(
                OSListing.tenant_id == tid,
                OSListing.product_id.in_(product_ids),
            )
            .all()
        )
        listings_by_product: dict[int, list[OSListing]] = {}
        for row in listing_rows:
            listings_by_product.setdefault(int(row.product_id), []).append(row)

        offer_rows = (
            db.query(OSSupplierOffer, OSSupplier)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(
                OSSupplierOffer.product_id.in_(product_ids),
                OSSupplierOffer.status == "active",
            )
            .order_by(
                OSSupplierOffer.product_id.asc(),
                OSSupplierOffer.supply_price_krw.asc(),
                OSSupplierOffer.id.asc(),
            )
            .all()
        )
        offers_by_product: dict[int, list[tuple[OSSupplierOffer, OSSupplier]]] = {}
        for offer, supplier in offer_rows:
            offers_by_product.setdefault(int(offer.product_id), []).append((offer, supplier))

        result: list[dict[str, Any]] = []
        for product in rows:
            listings = listings_by_product.get(int(product.id), [])
            offers = offers_by_product.get(int(product.id), [])
            best_offer = next(
                (
                    (offer, supplier)
                    for offer, supplier in offers
                    if int(offer.supply_price_krw or 0) > 0
                ),
                None,
            )
            active_listings = [row for row in listings if row.status == "active"]
            paused_listings = [row for row in listings if row.status == "paused"]
            sale_prices = [
                int(row.sale_price_krw or 0)
                for row in listings
                if int(row.sale_price_krw or 0) > 0
            ]

            result.append({
                "id": int(product.id),
                "sku": product.sku,
                "name": product.name,
                "brand": product.brand,
                "category": product.category,
                "status": product.status,
                "product_type": product.product_type,
                "fulfillment_mode": product.fulfillment_mode,
                "channels": sorted({
                    str(row.platform or "")
                    for row in active_listings
                    if str(row.platform or "")
                }),
                "listing_count": len(listings),
                "active_listing_count": len(active_listings),
                "paused_listing_count": len(paused_listings),
                "supplier_count": len({int(supplier.id) for _, supplier in offers}),
                "supplier_name": str(best_offer[1].name or "") if best_offer else "",
                "best_supply_price_krw": (
                    int(best_offer[0].supply_price_krw or 0)
                    if best_offer else 0
                ),
                "supplier_stock_qty": (
                    int(best_offer[0].stock_qty)
                    if best_offer and best_offer[0].stock_qty is not None
                    else None
                ),
                "min_sale_price_krw": min(sale_prices) if sale_prices else 0,
                "max_sale_price_krw": max(sale_prices) if sale_prices else 0,
                "updated_at": product.updated_at,
            })
        return result


def product_detail(tenant_id: int, product_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        product = db.query(OSProduct).filter(
            OSProduct.id == int(product_id),
            OSProduct.tenant_id == tid,
        ).first()
        if product is None:
            raise LookupError("product not found")

        variants = db.query(OSProductVariant).filter(
            OSProductVariant.product_id == int(product.id),
        ).order_by(OSProductVariant.id.asc()).all()

        offers = (
            db.query(OSSupplierOffer, OSSupplier)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(OSSupplierOffer.product_id == int(product.id))
            .order_by(OSSupplierOffer.status.asc(), OSSupplierOffer.supply_price_krw.asc())
            .all()
        )
        listings = db.query(OSListing).filter(
            OSListing.tenant_id == tid,
            OSListing.product_id == int(product.id),
        ).order_by(OSListing.platform.asc(), OSListing.id.asc()).all()

        history = (
            db.query(OSStateTransitionEvent)
            .filter(
                OSStateTransitionEvent.tenant_id == tid,
                OSStateTransitionEvent.entity_type == "product",
                OSStateTransitionEvent.entity_id == str(product.id),
            )
            .order_by(OSStateTransitionEvent.id.desc())
            .limit(50)
            .all()
        )

        return {
            "product": {
                "id": int(product.id),
                "sku": product.sku,
                "name": product.name,
                "brand": product.brand,
                "category": product.category,
                "origin": product.origin,
                "material": product.material,
                "status": product.status,
                "product_type": product.product_type,
                "fulfillment_mode": product.fulfillment_mode,
                "created_at": product.created_at,
                "updated_at": product.updated_at,
            },
            "variants": [{
                "id": int(row.id),
                "sku": row.sku,
                "option_key": row.option_key,
                "barcode": row.barcode,
                "status": row.status,
                "fulfillment_unit_cost_krw": row.fulfillment_unit_cost_krw,
                "fulfillment_shipping_cost_krw": row.fulfillment_shipping_cost_krw,
                "fulfillment_stock_qty": row.fulfillment_stock_qty,
                "fulfillment_reserved_qty": int(row.fulfillment_reserved_qty or 0),
                "fulfillment_unit_cost_known": bool(row.fulfillment_unit_cost_known),
                "fulfillment_shipping_cost_known": bool(row.fulfillment_shipping_cost_known),
                "fulfillment_stock_known": bool(row.fulfillment_stock_known),
                "fulfillment_lead_time_days": int(row.fulfillment_lead_time_days or 0),
            } for row in variants],
            "offers": [{
                "id": int(offer.id),
                "supplier_id": int(supplier.id),
                "supplier_code": supplier.code,
                "supplier_name": supplier.name,
                "supplier_product_id": offer.supplier_product_id,
                "supplier_variant_id": offer.supplier_variant_id,
                "supply_price_krw": int(offer.supply_price_krw or 0),
                "shipping_fee_krw": int(offer.shipping_fee_krw or 0),
                "stock_qty": offer.stock_qty,
                "status": offer.status,
                "last_synced_at": offer.last_synced_at,
            } for offer, supplier in offers],
            "listings": [{
                "id": int(row.id),
                "platform": row.platform,
                "account_key": row.account_key,
                "external_product_id": row.external_product_id,
                "status": row.status,
                "sale_price_krw": int(row.sale_price_krw or 0),
                "title": row.title,
                "error": row.error,
                "last_synced_at": row.last_synced_at,
            } for row in listings],
            "transitions": [{
                "id": int(row.id),
                "from_state": row.from_state,
                "to_state": row.to_state,
                "reason": row.reason,
                "actor": row.actor,
                "created_at": row.created_at,
            } for row in history],
        }


def orders(
    tenant_id: int,
    *,
    status: str = "",
    keyword: str = "",
    platform: str = "",
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        query = db.query(OSSalesOrder).filter(OSSalesOrder.tenant_id == tid)

        status_code = str(status or "").strip()
        if status_code:
            query = query.filter(OSSalesOrder.status == status_code)

        platform_code = str(platform or "").strip().lower()
        if platform_code:
            query = query.filter(func.lower(OSSalesOrder.platform) == platform_code)

        token = str(keyword or "").strip()
        if token:
            like = f"%{token}%"
            item_order_ids = (
                db.query(OSSalesOrderItem.order_id)
                .filter(OSSalesOrderItem.product_name.ilike(like) | OSSalesOrderItem.external_item_id.ilike(like))
                .subquery()
            )
            query = query.filter(
                (OSSalesOrder.external_order_id.ilike(like))
                | (OSSalesOrder.id.in_(item_order_ids))
            )

        rows = (
            query.order_by(OSSalesOrder.ordered_at.desc(), OSSalesOrder.id.desc())
            .offset(max(0, int(offset)))
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        order_ids = [int(row.id) for row in rows]
        if not order_ids:
            return []

        item_rows = (
            db.query(OSSalesOrderItem)
            .filter(OSSalesOrderItem.order_id.in_(order_ids))
            .order_by(OSSalesOrderItem.order_id.asc(), OSSalesOrderItem.id.asc())
            .all()
        )
        items_by_order: dict[int, list[OSSalesOrderItem]] = {}
        item_ids: list[int] = []
        for item in item_rows:
            items_by_order.setdefault(int(item.order_id), []).append(item)
            item_ids.append(int(item.id))

        fulfillment_by_item = {
            int(row.order_item_id): row
            for row in db.query(OSFulfillment).filter(
                OSFulfillment.order_item_id.in_(item_ids or [-1])
            ).all()
        }
        ops_by_item = {
            int(row.order_item_id): row
            for row in db.query(OSOrderOpsState).filter(
                OSOrderOpsState.order_item_id.in_(item_ids or [-1])
            ).all()
        }
        offer_ids = sorted({
            int(item.supplier_offer_id)
            for item in item_rows
            if item.supplier_offer_id
        })
        verification_by_offer = {
            int(row.offer_id): row
            for row in db.query(OSOfferVerification).filter(
                OSOfferVerification.offer_id.in_(offer_ids or [-1])
            ).all()
        }

        result: list[dict[str, Any]] = []
        for order in rows:
            items = items_by_order.get(int(order.id), [])
            fulfillments = [
                fulfillment_by_item[int(item.id)]
                for item in items
                if int(item.id) in fulfillment_by_item
            ]
            ops_states = [
                ops_by_item[int(item.id)]
                for item in items
                if int(item.id) in ops_by_item
            ]
            product_names = [str(item.product_name or "") for item in items if str(item.product_name or "")]
            suppliers = sorted({
                str(row.supplier_code or "")
                for row in fulfillments
                if str(row.supplier_code or "")
            })
            fulfillment_states = sorted({
                str(row.status or "")
                for row in fulfillments
                if str(row.status or "")
            })
            tracking_wait_count = sum(
                1
                for row in fulfillments
                if str(row.status or "") in {"ordered", "shipping"}
                and not str(row.tracking_number or "")
            )
            mapping_rows = [
                mapping_assessment(
                    item,
                    offer_verification=verification_by_offer.get(int(item.supplier_offer_id or 0)),
                )
                for item in items
            ]
            mapping_scores = [int(row["mapping_score"]) for row in mapping_rows]
            mapping_ready_count = sum(1 for row in mapping_rows if bool(row["mapping_ready"]))

            result.append({
                "id": int(order.id),
                "platform": order.platform,
                "account_key": order.account_key,
                "external_order_id": order.external_order_id,
                "status": order.status,
                "receiver_name": order.receiver_name,
                "item_count": len(items),
                "order_item_ids": [int(item.id) for item in items],
                "product_names": product_names[:3],
                "exception_count": sum(1 for item in items if str(item.exception_code or "")),
                "mapping_ready_count": mapping_ready_count,
                "mapping_exception_count": len(mapping_rows) - mapping_ready_count,
                "mapping_score_min": min(mapping_scores) if mapping_scores else 0,
                "mapping_score_avg": (
                    sum(mapping_scores) // len(mapping_scores)
                    if mapping_scores else 0
                ),
                "shipment_hold_count": sum(1 for row in ops_states if bool(row.shipment_hold)),
                "claim_blocked_count": sum(1 for row in ops_states if bool(row.claim_blocked)),
                "tracking_wait_count": tracking_wait_count,
                "supplier_codes": suppliers,
                "fulfillment_states": fulfillment_states,
                "amount_krw": sum(
                    int(item.unit_sale_price_krw or 0) * int(item.quantity or 0)
                    for item in items
                ),
                "ordered_at": order.ordered_at,
            })
        return result



def order_detail(tenant_id: int, order_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        order = db.query(OSSalesOrder).filter(
            OSSalesOrder.id == int(order_id),
            OSSalesOrder.tenant_id == tid,
        ).first()
        if order is None:
            raise LookupError("order not found")

        items = db.query(OSSalesOrderItem).filter(
            OSSalesOrderItem.order_id == int(order.id),
        ).order_by(OSSalesOrderItem.id.asc()).all()
        item_ids = [int(row.id) for row in items]

        fulfillments = {
            int(row.order_item_id): row
            for row in db.query(OSFulfillment).filter(
                OSFulfillment.order_item_id.in_(item_ids or [-1])
            ).all()
        }
        ops_states = {
            int(row.order_item_id): row
            for row in db.query(OSOrderOpsState).filter(
                OSOrderOpsState.order_item_id.in_(item_ids or [-1])
            ).all()
        }
        settlements = {
            int(row.order_item_id): row
            for row in db.query(OSSettlementLine).filter(
                OSSettlementLine.tenant_id == tid,
                OSSettlementLine.order_item_id.in_(item_ids or [-1]),
            ).all()
        }
        detail_offer_ids = sorted({
            int(item.supplier_offer_id)
            for item in items
            if item.supplier_offer_id
        })
        detail_verification_by_offer = {
            int(row.offer_id): row
            for row in db.query(OSOfferVerification).filter(
                OSOfferVerification.offer_id.in_(detail_offer_ids or [-1])
            ).all()
        }
        claims = db.query(OSOrderClaim).filter(
            OSOrderClaim.tenant_id == tid,
            OSOrderClaim.order_id == int(order.id),
        ).order_by(OSOrderClaim.updated_at.desc()).all()

        transitions = (
            db.query(OSStateTransitionEvent)
            .filter(
                OSStateTransitionEvent.tenant_id == tid,
                (
                    (OSStateTransitionEvent.entity_type == "order")
                    & (OSStateTransitionEvent.entity_id == str(order.id))
                )
                | (
                    (OSStateTransitionEvent.entity_type == "order_item")
                    & OSStateTransitionEvent.entity_id.in_([str(x) for x in item_ids] or ["-1"])
                ),
            )
            .order_by(OSStateTransitionEvent.id.desc())
            .limit(100)
            .all()
        )

        item_rows: list[dict[str, Any]] = []
        for item in items:
            fulfillment = fulfillments.get(int(item.id))
            ops = ops_states.get(int(item.id))
            settlement = settlements.get(int(item.id))
            mapping = mapping_assessment(
                item,
                offer_verification=detail_verification_by_offer.get(
                    int(item.supplier_offer_id or 0)
                ),
            )
            item_rows.append({
                "id": int(item.id),
                "external_item_id": item.external_item_id,
                "product_id": item.product_id,
                "variant_id": item.variant_id,
                "listing_id": item.listing_id,
                "listing_variant_id": item.listing_variant_id,
                "supplier_offer_id": item.supplier_offer_id,
                "fulfillment_mode": str(item.fulfillment_mode or "dropship"),
                "product_name": item.product_name,
                "quantity": int(item.quantity or 0),
                "unit_sale_price_krw": int(item.unit_sale_price_krw or 0),
                "amount_krw": int(item.unit_sale_price_krw or 0) * int(item.quantity or 0),
                "status": item.status,
                "exception_code": item.exception_code,
                "mapping_score": int(mapping["mapping_score"]),
                "mapping_ready": bool(mapping["mapping_ready"]),
                "mapping_issues": list(mapping["mapping_issues"]),
                "shipment_hold": bool(ops and ops.shipment_hold),
                "hold_reason": ops.hold_reason if ops else "",
                "claim_blocked": bool(ops and ops.claim_blocked),
                "shipment_deadline": ops.shipment_deadline if ops else None,
                "fulfillment": None if fulfillment is None else {
                    "id": int(fulfillment.id),
                    "supplier_code": fulfillment.supplier_code,
                    "supplier_order_id": fulfillment.supplier_order_id,
                    "fulfillment_mode": str(fulfillment.fulfillment_mode or "dropship"),
                    "status": fulfillment.status,
                    "supply_cost_krw": int(fulfillment.supply_cost_krw or 0),
                    "shipping_cost_krw": int(fulfillment.shipping_cost_krw or 0),
                    "supply_cost_known": bool(fulfillment.supply_cost_known),
                    "shipping_cost_known": bool(fulfillment.shipping_cost_known),
                    "delivery_company": fulfillment.delivery_company,
                    "tracking_number": fulfillment.tracking_number,
                    "invoice_registered": bool(fulfillment.invoice_registered),
                },
                "settlement": None if settlement is None else {
                    "status": settlement.status,
                    "gross_revenue_krw": int(settlement.gross_revenue_krw or 0),
                    "total_cost_krw": (
                        int(settlement.supply_cost_krw or 0)
                        + int(settlement.platform_fee_krw or 0)
                        + int(settlement.shipping_cost_krw or 0)
                        + int(settlement.ad_cost_krw or 0)
                        + int(settlement.return_cost_krw or 0)
                        + int(settlement.tax_cost_krw or 0)
                    ),
                    "net_profit_krw": int(settlement.net_profit_krw or 0),
                },
            })

        return {
            "order": {
                "id": int(order.id),
                "platform": order.platform,
                "account_key": order.account_key,
                "external_order_id": order.external_order_id,
                "status": order.status,
                "buyer_name": order.buyer_name,
                "receiver_name": order.receiver_name,
                "receiver_phone": order.receiver_phone,
                "shipping_address": order.shipping_address,
                "shipping_message": order.shipping_message,
                "ordered_at": order.ordered_at,
                "created_at": order.created_at,
                "updated_at": order.updated_at,
            },
            "items": item_rows,
            "claims": [{
                "id": int(row.id),
                "external_claim_id": row.external_claim_id,
                "external_item_id": row.external_item_id,
                "claim_type": row.claim_type,
                "status": row.status,
                "raw_status": row.raw_status,
                "reason": row.reason,
                "resolved_at": row.resolved_at,
                "updated_at": row.updated_at,
            } for row in claims],
            "transitions": [{
                "id": int(row.id),
                "entity_type": row.entity_type,
                "entity_id": row.entity_id,
                "from_state": row.from_state,
                "to_state": row.to_state,
                "reason": row.reason,
                "actor": row.actor,
                "created_at": row.created_at,
            } for row in transitions],
        }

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
            .limit(max(1, min(int(limit) * 3, 1000)))
            .all()
        )

        proposal_ids: list[int] = []
        for row in rows:
            if str(row.entity_type or "") != "ai_proposal":
                continue
            try:
                proposal_ids.append(int(row.entity_id))
            except Exception:
                continue
        proposals = {
            int(row.id): row
            for row in (
                db.query(OSAIActionProposal)
                .filter(
                    OSAIActionProposal.tenant_id == int(tenant_id),
                    OSAIActionProposal.id.in_(proposal_ids),
                )
                .all()
                if proposal_ids else []
            )
        }

        result: list[dict[str, Any]] = []
        risk_penalty = {"critical": 30, "high": 20, "medium": 10, "low": 0}
        for row in rows:
            confidence_score = None
            expected_benefit_bps = 0
            proposal_priority_score = None
            proposal_source = ""
            if str(row.entity_type or "") == "ai_proposal":
                try:
                    proposal = proposals.get(int(row.entity_id))
                except Exception:
                    proposal = None
                if proposal is not None:
                    proposal_source = str(proposal.source or "")
                    try:
                        evidence = json.loads(proposal.evidence_json or "{}")
                    except Exception:
                        evidence = {}
                    confidence = evidence.get("confidence") if isinstance(evidence, dict) else {}
                    if isinstance(confidence, dict):
                        confidence_score = int(confidence.get("proposal_confidence_score") or 0)
                        expected_benefit_bps = int(confidence.get("expected_benefit_bps") or 0)
                        raw_priority = int(confidence.get("priority_score") or confidence_score)
                        proposal_priority_score = max(
                            0,
                            raw_priority - risk_penalty.get(str(row.risk_level or "").lower(), 10),
                        )

            result.append({
                "id": int(row.id),
                "action_type": row.action_type,
                "entity_type": row.entity_type,
                "entity_id": row.entity_id,
                "summary": row.summary,
                "risk_level": row.risk_level,
                "status": row.status,
                "correlation_id": row.correlation_id,
                "requested_by": row.requested_by,
                "decided_by": row.decided_by,
                "requested_at": row.requested_at,
                "decided_at": row.decided_at,
                "expires_at": row.expires_at,
                "proposal_source": proposal_source,
                "confidence_score": confidence_score,
                "expected_benefit_bps": expected_benefit_bps,
                "priority_score": proposal_priority_score,
            })

        result.sort(
            key=lambda row: (
                -(int(row["priority_score"]) if row["priority_score"] is not None else -1),
                row["requested_at"],
                int(row["id"]),
            )
        )
        return result[: max(1, min(int(limit), 500))]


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
            "correlation_id": row.correlation_id,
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
            "correlation_id": row.correlation_id,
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
