"""Tenant-safe operational read models for Commerce OS v4."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.commerce_automation_models import OSInventoryAutomationState
from app.os.commerce_ops_models import OSInventoryPolicy
from app.os.models import (
    OSFulfillment,
    OSListing,
    OSProduct,
    OSSettlementLine,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


_FALLBACK_FEE_RATE = {
    "coupang": 0.105,
    "smartstore": 0.06,
}
_TARGET_MARGIN_RATE = 0.36
_MAX_PRICE_INCREASE_RATE = 0.05


def fulfillment_board(tenant_id: int, *, limit: int = 300) -> dict[str, Any]:
    """Return the order-item -> supplier-order -> tracking pipeline for one tenant."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        rows = (
            db.query(OSSalesOrderItem, OSSalesOrder, OSFulfillment)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .outerjoin(OSFulfillment, OSFulfillment.order_item_id == OSSalesOrderItem.id)
            .filter(OSSalesOrder.tenant_id == tid)
            .order_by(OSSalesOrderItem.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )

        metrics = {
            "total": len(rows),
            "approval_wait": 0,
            "ordering": 0,
            "ordered": 0,
            "tracking_wait": 0,
            "shipped": 0,
            "exceptions": 0,
        }
        items: list[dict[str, Any]] = []

        for item, order, fulfillment in rows:
            fulfillment_status = str(fulfillment.status or "") if fulfillment else ""
            error = str(item.exception_code or "")
            if fulfillment and (fulfillment.failure_code or fulfillment.failure_message):
                error = str(fulfillment.failure_message or fulfillment.failure_code)

            if fulfillment_status == "pending_approval":
                metrics["approval_wait"] += 1
            if fulfillment_status in {"approved", "ordering"}:
                metrics["ordering"] += 1
            if fulfillment_status in {"ordered", "shipping", "shipped", "completed"}:
                metrics["ordered"] += 1
            if fulfillment and fulfillment.supplier_order_id and not fulfillment.invoice_registered:
                metrics["tracking_wait"] += 1
            if fulfillment and fulfillment.invoice_registered:
                metrics["shipped"] += 1
            if error or item.status == "exception" or fulfillment_status == "failed":
                metrics["exceptions"] += 1

            quantity = max(1, int(item.quantity or 1))
            sale_amount = int(item.unit_sale_price_krw or 0) * quantity
            cost_amount = 0
            if fulfillment:
                cost_amount = int(fulfillment.supply_cost_krw or 0) + int(
                    fulfillment.shipping_cost_krw or 0
                )

            items.append({
                "order_item_id": int(item.id),
                "order_id": int(order.id),
                "platform": str(order.platform or ""),
                "external_order_id": str(order.external_order_id or ""),
                "external_item_id": str(item.external_item_id or ""),
                "product_name": str(item.product_name or ""),
                "quantity": quantity,
                "sale_amount_krw": sale_amount,
                "item_status": str(item.status or ""),
                "fulfillment_id": int(fulfillment.id) if fulfillment else None,
                "fulfillment_status": fulfillment_status,
                "supplier_code": str(fulfillment.supplier_code or "") if fulfillment else "",
                "supplier_order_id": str(fulfillment.supplier_order_id or "") if fulfillment else "",
                "cost_amount_krw": cost_amount,
                "delivery_company": str(fulfillment.delivery_company or "") if fulfillment else "",
                "tracking_number": str(fulfillment.tracking_number or "") if fulfillment else "",
                "invoice_registered": bool(fulfillment.invoice_registered) if fulfillment else False,
                "error": error,
                "ordered_at": order.ordered_at,
            })

        return {"metrics": metrics, "items": items}


def _is_market_import_supplier(code: str) -> bool:
    token = str(code or "").strip().lower()
    return (
        token.endswith("_import")
        or token.startswith("coupang_import")
        or token.startswith("smartstore_import")
        or token.startswith("market_clone_")
    )


def pricing_board(
    tenant_id: int,
    *,
    limit: int = 300,
    offset: int = 0,
    keyword: str = "",
    platform: str = "",
    risk: str = "",
    product_ids: list[int] | tuple[int, ...] | None = None,
    listing_ids: list[int] | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Tenant-safe price/margin intelligence based on verified supplier costs.

    Supplier price + supplier shipping must both be explicitly verified before
    they can participate in margin calculations. Marketplace fee is still an
    estimate until tenant/category-specific fee policies are connected.

    Recommended upward changes are capped at +5% per proposal cycle.
    """
    ensure_os_schema()
    tid = int(tenant_id)

    with get_db() as db:
        query = (
            db.query(OSListing, OSProduct)
            .join(OSProduct, OSProduct.id == OSListing.product_id)
            .filter(
                OSListing.tenant_id == tid,
                OSProduct.tenant_id == tid,
                OSListing.status.in_(["active", "paused", "failed", "pending_approval"]),
            )
        )

        selected_product_ids = sorted({
            int(value) for value in (product_ids or []) if int(value) > 0
        })
        selected_listing_ids = sorted({
            int(value) for value in (listing_ids or []) if int(value) > 0
        })
        if selected_product_ids:
            query = query.filter(OSListing.product_id.in_(selected_product_ids))
        if selected_listing_ids:
            query = query.filter(OSListing.id.in_(selected_listing_ids))

        token = str(keyword or "").strip()
        if token:
            like = f"%{token}%"
            query = query.filter(
                (OSProduct.name.ilike(like))
                | (OSProduct.sku.ilike(like))
                | (OSProduct.brand.ilike(like))
                | (OSListing.external_product_id.ilike(like))
            )

        platform_code = str(platform or "").strip().lower()
        if platform_code:
            query = query.filter(func.lower(OSListing.platform) == platform_code)

        rows = (
            query
            .order_by(OSListing.updated_at.desc(), OSListing.id.desc())
            .limit(10000)
            .all()
        )

        product_id_set = sorted({int(product.id) for _, product in rows})
        offer_rows = []
        if product_id_set:
            offer_rows = (
                db.query(OSSupplierOffer, OSOfferVerification, OSSupplier)
                .outerjoin(
                    OSOfferVerification,
                    OSOfferVerification.offer_id == OSSupplierOffer.id,
                )
                .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
                .filter(
                    OSSupplierOffer.product_id.in_(product_id_set),
                    OSSupplierOffer.status == "active",
                )
                .order_by(
                    OSSupplierOffer.product_id.asc(),
                    OSSupplierOffer.supply_price_krw.asc(),
                    OSSupplierOffer.shipping_fee_krw.asc(),
                    OSSupplierOffer.id.asc(),
                )
                .all()
            )

        real_offer_counts: dict[int, int] = {}
        verified_cost_counts: dict[int, int] = {}
        best_verified: dict[int, tuple[OSSupplierOffer, OSOfferVerification, OSSupplier]] = {}
        for offer, verification, supplier in offer_rows:
            pid = int(offer.product_id)
            if _is_market_import_supplier(str(supplier.code or "")):
                continue
            real_offer_counts[pid] = real_offer_counts.get(pid, 0) + 1
            if not (
                verification is not None
                and bool(verification.price_known)
                and bool(verification.shipping_fee_known)
                and int(offer.supply_price_krw or 0) > 0
            ):
                continue
            verified_cost_counts[pid] = verified_cost_counts.get(pid, 0) + 1
            best_verified.setdefault(pid, (offer, verification, supplier))

        all_items: list[dict[str, Any]] = []
        metrics = {
            "listings": len(rows),
            "profitable": 0,
            "below_target": 0,
            "cost_unknown": 0,
            "cost_verified": 0,
            "cost_unverified": 0,
            "no_supplier_offer": 0,
            "negative_margin": 0,
            "proposal_eligible": 0,
        }

        for listing, product in rows:
            pid = int(product.id)
            selected_offer = best_verified.get(pid)
            offer = selected_offer[0] if selected_offer else None
            verification = selected_offer[1] if selected_offer else None
            supplier = selected_offer[2] if selected_offer else None

            sale_price = max(0, int(listing.sale_price_krw or 0))
            cost_verified = offer is not None
            supply_price = int(offer.supply_price_krw or 0) if offer else 0
            supplier_shipping = int(offer.shipping_fee_krw or 0) if offer else 0
            fee_rate = float(
                _FALLBACK_FEE_RATE.get(
                    str(listing.platform or "").lower(),
                    0.10,
                )
            )
            fee_amount = int(round(sale_price * fee_rate)) if sale_price > 0 else 0
            contribution = (
                sale_price - supply_price - supplier_shipping - fee_amount
                if cost_verified
                else 0
            )
            margin_rate = (
                contribution / sale_price
                if cost_verified and sale_price > 0
                else 0.0
            )

            real_count = int(real_offer_counts.get(pid, 0))
            if not cost_verified:
                risk_code = "COST_UNKNOWN"
                metrics["cost_unknown"] += 1
                if real_count:
                    cost_status = "UNVERIFIED"
                    metrics["cost_unverified"] += 1
                else:
                    cost_status = "NO_OFFER"
                    metrics["no_supplier_offer"] += 1
            else:
                cost_status = "VERIFIED"
                metrics["cost_verified"] += 1
                if contribution < 0:
                    risk_code = "NEGATIVE"
                    metrics["negative_margin"] += 1
                elif margin_rate < _TARGET_MARGIN_RATE:
                    risk_code = "BELOW_TARGET"
                    metrics["below_target"] += 1
                else:
                    risk_code = "OK"
                    metrics["profitable"] += 1

            uncapped_target_price = 0
            recommended_price = 0
            recommendation_capped = False
            denominator = 1.0 - fee_rate - _TARGET_MARGIN_RATE
            if cost_verified and sale_price > 0 and denominator > 0.01:
                uncapped_target_price = int(
                    ((supply_price + supplier_shipping) / denominator + 9) // 10 * 10
                )
                if uncapped_target_price > sale_price:
                    max_safe_price = int(
                        (sale_price * (1.0 + _MAX_PRICE_INCREASE_RATE)) // 10 * 10
                    )
                    max_safe_price = max(sale_price, max_safe_price)
                    recommended_price = min(uncapped_target_price, max_safe_price)
                    recommendation_capped = recommended_price < uncapped_target_price

            proposal_eligible = bool(
                cost_verified
                and risk_code in {"NEGATIVE", "BELOW_TARGET"}
                and recommended_price > sale_price
                and str(listing.external_product_id or "")
            )
            if proposal_eligible:
                metrics["proposal_eligible"] += 1

            stock_verified = bool(verification and verification.stock_known)
            all_items.append({
                "listing_id": int(listing.id),
                "product_id": pid,
                "offer_id": int(offer.id) if offer else None,
                "supplier_code": str(supplier.code or "") if supplier else "",
                "verification_source": (
                    str(verification.verification_source or "")
                    if verification else ""
                ),
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "brand": str(product.brand or ""),
                "platform": str(listing.platform or ""),
                "listing_status": str(listing.status or ""),
                "external_product_id": str(listing.external_product_id or ""),
                "sale_price_krw": sale_price,
                "cost_verified": cost_verified,
                "cost_status": cost_status,
                "real_offer_count": real_count,
                "verified_cost_offer_count": int(verified_cost_counts.get(pid, 0)),
                "supply_price_krw": supply_price,
                "supplier_shipping_krw": supplier_shipping,
                "estimated_fee_rate": fee_rate,
                "estimated_fee_krw": fee_amount,
                "estimated_contribution_krw": contribution,
                "estimated_margin_rate": margin_rate,
                "target_margin_rate": _TARGET_MARGIN_RATE,
                "uncapped_target_price_krw": uncapped_target_price,
                "recommended_price_krw": recommended_price,
                "recommendation_capped": recommendation_capped,
                "max_price_increase_rate": _MAX_PRICE_INCREASE_RATE,
                "proposal_eligible": proposal_eligible,
                "risk": risk_code,
                "supplier_stock_qty": (
                    int(offer.stock_qty)
                    if offer and stock_verified and offer.stock_qty is not None
                    else None
                ),
                "stock_verified": stock_verified,
                "offer_last_synced_at": offer.last_synced_at if offer else None,
                "listing_updated_at": listing.updated_at,
                "estimation_note": (
                    "공급가·공급처 배송비는 검증 완료된 SupplierOffer만 사용합니다. "
                    "판매채널 수수료는 tenant/카테고리 실제 수수료 연결 전 fallback 추정치입니다."
                ),
            })

        risk_filter = str(risk or "").strip().upper()
        filtered = [
            row for row in all_items
            if not risk_filter or str(row["risk"]) == risk_filter
        ]

        # Exact selected-listing/product calls are used by proposal creation and
        # should not be silently paginated.
        if selected_listing_ids or selected_product_ids:
            page = filtered
            page_offset = 0
            page_limit = len(filtered)
        else:
            page_offset = max(0, int(offset))
            page_limit = max(1, min(int(limit), 500))
            page = filtered[page_offset:page_offset + page_limit]

        return {
            "metrics": metrics,
            "policy": {
                "target_margin_rate": _TARGET_MARGIN_RATE,
                "max_price_increase_rate": _MAX_PRICE_INCREASE_RATE,
                "fallback_fee_rate": dict(_FALLBACK_FEE_RATE),
                "fee_estimated": True,
                "supplier_cost_requires_verification": True,
            },
            "items": page,
            "count": len(filtered),
            "limit": page_limit,
            "offset": page_offset,
        }



def inventory_board(
    tenant_id: int,
    *,
    limit: int = 100,
    offset: int = 0,
    keyword: str = "",
    risk: str = "",
    product_ids: list[int] | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Return verified-stock inventory intelligence per master product.

    Only real supplier offers with stock_known=True participate in stock
    observations. Marketplace-import placeholders and unverified stock are shown
    as unknown and can never drive sold-out/restock automation.
    """
    ensure_os_schema()
    tid = int(tenant_id)
    freshness_hours = 72
    stale_before = datetime.utcnow() - timedelta(hours=freshness_hours)

    with get_db() as db:
        query = db.query(OSProduct).filter(
            OSProduct.tenant_id == tid,
            OSProduct.status != "archived",
        )

        selected_product_ids = sorted({
            int(value) for value in (product_ids or []) if int(value) > 0
        })
        if selected_product_ids:
            query = query.filter(OSProduct.id.in_(selected_product_ids))

        token = str(keyword or "").strip()
        if token:
            like = f"%{token}%"
            query = query.filter(
                (OSProduct.name.ilike(like))
                | (OSProduct.sku.ilike(like))
                | (OSProduct.brand.ilike(like))
            )

        products = (
            query
            .order_by(OSProduct.updated_at.desc(), OSProduct.id.desc())
            .limit(10000)
            .all()
        )
        product_id_set = [int(row.id) for row in products]

        offer_rows = []
        policies = {}
        states = {}
        listings_by_product: dict[int, list[OSListing]] = {}
        if product_id_set:
            offer_rows = (
                db.query(OSSupplierOffer, OSOfferVerification, OSSupplier)
                .outerjoin(
                    OSOfferVerification,
                    OSOfferVerification.offer_id == OSSupplierOffer.id,
                )
                .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
                .filter(
                    OSSupplierOffer.product_id.in_(product_id_set),
                    OSSupplierOffer.status == "active",
                )
                .order_by(
                    OSSupplierOffer.product_id.asc(),
                    OSSupplierOffer.id.asc(),
                )
                .all()
            )
            policies = {
                int(row.product_id): row
                for row in db.query(OSInventoryPolicy).filter(
                    OSInventoryPolicy.product_id.in_(product_id_set)
                ).all()
            }
            states = {
                int(row.product_id): row
                for row in db.query(OSInventoryAutomationState).filter(
                    OSInventoryAutomationState.product_id.in_(product_id_set)
                ).all()
            }
            for listing in db.query(OSListing).filter(
                OSListing.tenant_id == tid,
                OSListing.product_id.in_(product_id_set),
                OSListing.status.in_(["active", "paused", "pending_approval", "failed"]),
            ).all():
                listings_by_product.setdefault(int(listing.product_id), []).append(listing)

        real_offers_by_product: dict[
            int, list[tuple[OSSupplierOffer, OSOfferVerification | None, OSSupplier]]
        ] = {}
        for offer, verification, supplier in offer_rows:
            if _is_market_import_supplier(str(supplier.code or "")):
                continue
            real_offers_by_product.setdefault(int(offer.product_id), []).append(
                (offer, verification, supplier)
            )

        metrics = {
            "products": len(products),
            "known_stock": 0,
            "unknown_stock": 0,
            "stock_verified": 0,
            "stock_unverified": 0,
            "no_supplier_offer": 0,
            "low_stock": 0,
            "sold_out": 0,
            "stale": 0,
            "auto_sold_out": 0,
            "proposal_eligible": 0,
        }
        all_items: list[dict[str, Any]] = []

        for product in products:
            pid = int(product.id)
            offer_rows_for_product = real_offers_by_product.get(pid, [])
            verified_stock_rows = [
                (offer, verification, supplier)
                for offer, verification, supplier in offer_rows_for_product
                if (
                    verification is not None
                    and bool(verification.stock_known)
                    and offer.stock_qty is not None
                )
            ]

            observed_stock = (
                max(int(offer.stock_qty or 0) for offer, _, _ in verified_stock_rows)
                if verified_stock_rows
                else None
            )

            evidence_times: list[datetime] = []
            for offer, verification, _ in verified_stock_rows:
                for candidate in (
                    offer.last_synced_at,
                    verification.verified_at if verification else None,
                    verification.updated_at if verification else None,
                ):
                    if candidate is not None:
                        evidence_times.append(candidate)
            latest_sync = max(evidence_times) if evidence_times else None

            policy = policies.get(pid)
            state = states.get(pid)
            listings = listings_by_product.get(pid, [])
            safety_stock = int(policy.safety_stock or 0) if policy else 0
            reserved_qty = int(policy.reserved_qty or 0) if policy else 0
            threshold = safety_stock + reserved_qty
            is_stale = bool(
                observed_stock is not None
                and (latest_sync is None or latest_sync < stale_before)
            )

            real_offer_count = len(offer_rows_for_product)
            verified_stock_offer_count = len(verified_stock_rows)
            if observed_stock is None:
                risk_code = "UNKNOWN"
                stock_status = "UNVERIFIED" if real_offer_count else "NO_OFFER"
                metrics["unknown_stock"] += 1
                if real_offer_count:
                    metrics["stock_unverified"] += 1
                else:
                    metrics["no_supplier_offer"] += 1
            else:
                stock_status = "VERIFIED"
                metrics["known_stock"] += 1
                metrics["stock_verified"] += 1
                # Freshness takes precedence over quantity-based automation.
                if is_stale:
                    risk_code = "STALE"
                    metrics["stale"] += 1
                elif observed_stock <= 0:
                    risk_code = "SOLD_OUT"
                    metrics["sold_out"] += 1
                elif observed_stock <= threshold:
                    risk_code = "LOW"
                    metrics["low_stock"] += 1
                else:
                    risk_code = "OK"

            auto_sold_out = bool(state.auto_sold_out) if state else False
            if auto_sold_out:
                metrics["auto_sold_out"] += 1

            sellable = bool(policy.sellable) if policy else True
            auto_soldout_enabled = bool(policy.auto_soldout) if policy else False
            active_listing_count = sum(1 for row in listings if row.status == "active")
            paused_listing_count = sum(1 for row in listings if row.status == "paused")

            proposal_action = ""
            if (
                stock_status == "VERIFIED"
                and not is_stale
                and auto_soldout_enabled
                and sellable
            ):
                if not auto_sold_out and risk_code in {"SOLD_OUT", "LOW"} and active_listing_count:
                    proposal_action = "sold_out"
                elif auto_sold_out and risk_code == "OK":
                    proposal_action = "restore"

            proposal_eligible = bool(proposal_action)
            if proposal_eligible:
                metrics["proposal_eligible"] += 1

            best_verified_cost = None
            for offer, verification, supplier in offer_rows_for_product:
                if (
                    verification is not None
                    and bool(verification.price_known)
                    and bool(verification.shipping_fee_known)
                    and int(offer.supply_price_krw or 0) > 0
                ):
                    row = (
                        int(offer.supply_price_krw or 0) + int(offer.shipping_fee_krw or 0),
                        offer,
                        supplier,
                    )
                    if best_verified_cost is None or row[0] < best_verified_cost[0]:
                        best_verified_cost = row

            all_items.append({
                "product_id": pid,
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "brand": str(product.brand or ""),
                "product_status": str(product.status or ""),
                "product_type": str(product.product_type or ""),
                "observed_stock": observed_stock,
                "stock_verified": stock_status == "VERIFIED",
                "stock_status": stock_status,
                "real_offer_count": real_offer_count,
                "verified_stock_offer_count": verified_stock_offer_count,
                "safety_stock": safety_stock,
                "reserved_qty": reserved_qty,
                "threshold_stock": threshold,
                "sellable_stock": (
                    max(0, int(observed_stock) - reserved_qty)
                    if observed_stock is not None else None
                ),
                "best_supply_price_krw": (
                    int(best_verified_cost[1].supply_price_krw or 0)
                    if best_verified_cost else 0
                ),
                "best_shipping_fee_krw": (
                    int(best_verified_cost[1].shipping_fee_krw or 0)
                    if best_verified_cost else 0
                ),
                "supplier_code": (
                    str(best_verified_cost[2].code or "")
                    if best_verified_cost else ""
                ),
                "active_listing_count": active_listing_count,
                "paused_listing_count": paused_listing_count,
                "listing_count": len(listings),
                "auto_soldout_enabled": auto_soldout_enabled,
                "sellable": sellable,
                "auto_sold_out": auto_sold_out,
                "low_stock_confirmations": int(state.low_stock_confirmations or 0) if state else 0,
                "restock_confirmations": int(state.restock_confirmations or 0) if state else 0,
                "last_action": str(state.last_action or "") if state else "",
                "last_error": str(state.last_error or "") if state else "",
                "last_checked_at": state.last_checked_at if state else None,
                "offer_last_synced_at": latest_sync,
                "is_stale": is_stale,
                "risk": risk_code,
                "proposal_action": proposal_action,
                "proposal_eligible": proposal_eligible,
            })

        risk_filter = str(risk or "").strip().upper()
        filtered = [
            row for row in all_items
            if not risk_filter or str(row["risk"]) == risk_filter
        ]

        if selected_product_ids:
            page = filtered
            page_offset = 0
            page_limit = len(filtered)
        else:
            page_offset = max(0, int(offset))
            page_limit = max(1, min(int(limit), 500))
            page = filtered[page_offset:page_offset + page_limit]

        return {
            "metrics": metrics,
            "freshness_hours": freshness_hours,
            "policy": {
                "verified_stock_required": True,
                "stale_stock_can_mutate": False,
                "auto_soldout_default": False,
            },
            "items": page,
            "count": len(filtered),
            "limit": page_limit,
            "offset": page_offset,
        }



def settlement_board(tenant_id: int, *, limit: int = 300) -> dict[str, Any]:
    """Return the canonical tenant P&L ledger and exact accumulated costs."""
    ensure_os_schema()
    tid = int(tenant_id)

    with get_db() as db:
        rows = (
            db.query(OSSettlementLine, OSSalesOrderItem, OSSalesOrder)
            .join(OSSalesOrderItem, OSSalesOrderItem.id == OSSettlementLine.order_item_id)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSettlementLine.tenant_id == tid,
                OSSalesOrder.tenant_id == tid,
            )
            .order_by(OSSettlementLine.updated_at.desc(), OSSettlementLine.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )

        totals = {
            "lines": len(rows),
            "gross_revenue_krw": 0,
            "supply_cost_krw": 0,
            "platform_fee_krw": 0,
            "shipping_cost_krw": 0,
            "ad_cost_krw": 0,
            "return_cost_krw": 0,
            "tax_cost_krw": 0,
            "net_profit_krw": 0,
            "settled_lines": 0,
            "provisional_lines": 0,
        }
        items: list[dict[str, Any]] = []

        for line, item, order in rows:
            gross = int(line.gross_revenue_krw or 0)
            supply = int(line.supply_cost_krw or 0)
            fee = int(line.platform_fee_krw or 0)
            shipping = int(line.shipping_cost_krw or 0)
            ad = int(line.ad_cost_krw or 0)
            returns = int(line.return_cost_krw or 0)
            tax = int(line.tax_cost_krw or 0)
            profit = int(line.net_profit_krw or 0)
            margin_rate = (profit / gross) if gross > 0 else 0.0

            totals["gross_revenue_krw"] += gross
            totals["supply_cost_krw"] += supply
            totals["platform_fee_krw"] += fee
            totals["shipping_cost_krw"] += shipping
            totals["ad_cost_krw"] += ad
            totals["return_cost_krw"] += returns
            totals["tax_cost_krw"] += tax
            totals["net_profit_krw"] += profit
            if line.status == "settled":
                totals["settled_lines"] += 1
            else:
                totals["provisional_lines"] += 1

            items.append({
                "settlement_line_id": int(line.id),
                "order_item_id": int(item.id),
                "platform": str(line.platform or order.platform or ""),
                "external_order_id": str(order.external_order_id or ""),
                "external_item_id": str(item.external_item_id or ""),
                "product_name": str(item.product_name or ""),
                "quantity": max(1, int(item.quantity or 1)),
                "status": str(line.status or ""),
                "gross_revenue_krw": gross,
                "supply_cost_krw": supply,
                "platform_fee_krw": fee,
                "shipping_cost_krw": shipping,
                "ad_cost_krw": ad,
                "return_cost_krw": returns,
                "tax_cost_krw": tax,
                "net_profit_krw": profit,
                "margin_rate": margin_rate,
                "settled_at": line.settled_at,
                "updated_at": line.updated_at,
            })

        gross_total = int(totals["gross_revenue_krw"])
        totals["margin_rate"] = (
            int(totals["net_profit_krw"]) / gross_total
            if gross_total > 0
            else 0.0
        )
        totals["total_cost_krw"] = (
            int(totals["supply_cost_krw"])
            + int(totals["platform_fee_krw"])
            + int(totals["shipping_cost_krw"])
            + int(totals["ad_cost_krw"])
            + int(totals["return_cost_krw"])
            + int(totals["tax_cost_krw"])
        )

        return {"metrics": totals, "items": items}
