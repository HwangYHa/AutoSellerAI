"""Tenant-safe operational read models for Commerce OS v4."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.commerce_automation_models import OSChannelSettlement, OSInventoryAutomationState
from app.os.commerce_ops_models import OSInventoryPolicy
from app.os.models import (
    OSFulfillment,
    OSListing,
    OSProduct,
    OSProductVariant,
    OSSettlementLine,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


_FALLBACK_FEE_BPS = {
    "coupang": 1050,
    "smartstore": 600,
}
_TARGET_MARGIN_BPS = 3600
_MAX_PRICE_INCREASE_BPS = 500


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
            if (
                fulfillment
                and fulfillment_status in {"ordered", "shipping"}
                and not fulfillment.invoice_registered
                and (
                    bool(fulfillment.supplier_order_id)
                    or str(fulfillment.fulfillment_mode or "dropship") != "dropship"
                )
            ):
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
                "fulfillment_mode": (
                    str(fulfillment.fulfillment_mode or item.fulfillment_mode or "dropship")
                    if fulfillment else str(item.fulfillment_mode or "dropship")
                ),
                "supplier_code": str(fulfillment.supplier_code or "") if fulfillment else "",
                "supplier_order_id": str(fulfillment.supplier_order_id or "") if fulfillment else "",
                "cost_amount_krw": cost_amount,
                "supply_cost_known": bool(fulfillment.supply_cost_known) if fulfillment else False,
                "shipping_cost_known": bool(fulfillment.shipping_cost_known) if fulfillment else False,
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
        internal_profiles_by_product: dict[int, list[OSProductVariant]] = {}
        if product_id_set:
            for profile in db.query(OSProductVariant).filter(
                OSProductVariant.product_id.in_(product_id_set),
                OSProductVariant.status == "active",
            ).all():
                internal_profiles_by_product.setdefault(int(profile.product_id), []).append(profile)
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
            fulfillment_mode = str(product.fulfillment_mode or "dropship").lower()
            internal_profiles = internal_profiles_by_product.get(pid, [])
            internal_complete = bool(
                fulfillment_mode != "dropship"
                and internal_profiles
                and all(
                    bool(profile.fulfillment_unit_cost_known)
                    and profile.fulfillment_unit_cost_krw is not None
                    and bool(profile.fulfillment_shipping_cost_known)
                    and profile.fulfillment_shipping_cost_krw is not None
                    for profile in internal_profiles
                )
            )
            internal_profile = (
                max(
                    internal_profiles,
                    key=lambda profile: (
                        int(profile.fulfillment_unit_cost_krw or 0)
                        + int(profile.fulfillment_shipping_cost_krw or 0)
                    ),
                )
                if internal_complete else None
            )

            sale_price = max(0, int(listing.sale_price_krw or 0))
            if fulfillment_mode == "dropship":
                cost_verified = offer is not None
                supply_price = int(offer.supply_price_krw or 0) if offer else 0
                supplier_shipping = int(offer.shipping_fee_krw or 0) if offer else 0
                cost_source = "supplier_offer"
            else:
                cost_verified = internal_profile is not None
                supply_price = (
                    int(internal_profile.fulfillment_unit_cost_krw or 0)
                    if internal_profile else 0
                )
                supplier_shipping = (
                    int(internal_profile.fulfillment_shipping_cost_krw or 0)
                    if internal_profile else 0
                )
                cost_source = "internal_profile"
            fee_rate_bps = int(
                _FALLBACK_FEE_BPS.get(
                    str(listing.platform or "").lower(),
                    1000,
                )
            )
            fee_amount = (
                (sale_price * fee_rate_bps + 5_000) // 10_000
                if sale_price > 0 else 0
            )
            contribution = (
                sale_price - supply_price - supplier_shipping - fee_amount
                if cost_verified
                else 0
            )
            margin_bps = (
                (contribution * 10_000) // sale_price
                if cost_verified and sale_price > 0
                else 0
            )
            margin_rate = margin_bps / 10_000

            real_count = int(real_offer_counts.get(pid, 0))
            if not cost_verified:
                risk_code = "COST_UNKNOWN"
                metrics["cost_unknown"] += 1
                if fulfillment_mode != "dropship":
                    cost_status = "UNVERIFIED"
                    metrics["cost_unverified"] += 1
                elif real_count:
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
                elif margin_bps < _TARGET_MARGIN_BPS:
                    risk_code = "BELOW_TARGET"
                    metrics["below_target"] += 1
                else:
                    risk_code = "OK"
                    metrics["profitable"] += 1

            bep_price = 0
            uncapped_target_price = 0
            recommended_price = 0
            recommendation_capped = False
            base_cost = supply_price + supplier_shipping if cost_verified else 0
            bep_denominator_bps = 10_000 - fee_rate_bps
            if cost_verified and bep_denominator_bps > 100:
                raw_bep = (base_cost * 10_000 + bep_denominator_bps - 1) // bep_denominator_bps
                bep_price = ((raw_bep + 9) // 10) * 10
            denominator_bps = 10_000 - fee_rate_bps - _TARGET_MARGIN_BPS
            if cost_verified and sale_price > 0 and denominator_bps > 100:
                raw_target = (
                    base_cost * 10_000 + denominator_bps - 1
                ) // denominator_bps
                uncapped_target_price = ((raw_target + 9) // 10) * 10
                if uncapped_target_price > sale_price:
                    max_safe_price = (
                        sale_price * (10_000 + _MAX_PRICE_INCREASE_BPS)
                    ) // 10_000
                    max_safe_price = (max_safe_price // 10) * 10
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

            if fulfillment_mode == "dropship":
                stock_verified = bool(verification and verification.stock_known)
                effective_stock = (
                    int(offer.stock_qty)
                    if offer and stock_verified and offer.stock_qty is not None
                    else None
                )
            elif fulfillment_mode == "stocked":
                stock_verified = bool(
                    internal_profiles
                    and all(
                        bool(profile.fulfillment_stock_known)
                        and profile.fulfillment_stock_qty is not None
                        for profile in internal_profiles
                    )
                )
                effective_stock = (
                    sum(
                        max(
                            0,
                            int(profile.fulfillment_stock_qty or 0)
                            - int(profile.fulfillment_reserved_qty or 0),
                        )
                        for profile in internal_profiles
                    )
                    if stock_verified else None
                )
            else:
                stock_verified = True
                effective_stock = None
            all_items.append({
                "listing_id": int(listing.id),
                "product_id": pid,
                "offer_id": int(offer.id) if fulfillment_mode == "dropship" and offer else None,
                "fulfillment_mode": fulfillment_mode,
                "cost_source": cost_source,
                "supplier_code": (
                    str(supplier.code or "")
                    if fulfillment_mode == "dropship" and supplier else ""
                ),
                "verification_source": (
                    str(verification.verification_source or "")
                    if fulfillment_mode == "dropship" and verification
                    else ("internal_profile" if cost_verified else "")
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
                "estimated_fee_rate": fee_rate_bps / 10_000,
                "estimated_fee_krw": fee_amount,
                "estimated_contribution_krw": contribution,
                "estimated_margin_rate": margin_rate,
                "target_margin_rate": _TARGET_MARGIN_BPS / 10_000,
                "bep_price_krw": bep_price,
                "uncapped_target_price_krw": uncapped_target_price,
                "recommended_price_krw": recommended_price,
                "recommendation_capped": recommendation_capped,
                "max_price_increase_rate": _MAX_PRICE_INCREASE_BPS / 10_000,
                "proposal_eligible": proposal_eligible,
                "risk": risk_code,
                "supplier_stock_qty": effective_stock,
                "stock_verified": stock_verified,
                "offer_last_synced_at": (
                    offer.last_synced_at
                    if fulfillment_mode == "dropship" and offer else None
                ),
                "listing_updated_at": listing.updated_at,
                "estimation_note": (
                    (
                        "공급가·공급처 배송비는 검증 완료된 SupplierOffer만 사용합니다. "
                        if fulfillment_mode == "dropship"
                        else "비위탁 원가·출고비는 확인된 내부 Fulfillment Profile만 사용하며, 옵션별 비용이 다르면 가장 보수적인 비용을 사용합니다. "
                    )
                    + "판매채널 수수료는 tenant/카테고리 실제 수수료 연결 전 fallback 추정치입니다."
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
                "target_margin_rate": _TARGET_MARGIN_BPS / 10_000,
                "max_price_increase_rate": _MAX_PRICE_INCREASE_BPS / 10_000,
                "fallback_fee_rate": {
                    key: value / 10_000 for key, value in _FALLBACK_FEE_BPS.items()
                },
                "target_margin_bps": _TARGET_MARGIN_BPS,
                "max_price_increase_bps": _MAX_PRICE_INCREASE_BPS,
                "fallback_fee_bps": dict(_FALLBACK_FEE_BPS),
                "fee_estimated": True,
                "supplier_cost_requires_verification": True,
                "internal_cost_requires_verification": True,
                "supported_fulfillment_modes": ["dropship", "stocked", "made_to_order", "oem", "manual"],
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
        internal_variants_by_product: dict[int, list[OSProductVariant]] = {}
        policies = {}
        states = {}
        listings_by_product: dict[int, list[OSListing]] = {}
        if product_id_set:
            for profile in db.query(OSProductVariant).filter(
                OSProductVariant.product_id.in_(product_id_set),
                OSProductVariant.status == "active",
            ).all():
                internal_variants_by_product.setdefault(int(profile.product_id), []).append(profile)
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
            "not_applicable": 0,
        }
        all_items: list[dict[str, Any]] = []

        for product in products:
            pid = int(product.id)
            fulfillment_mode = str(product.fulfillment_mode or "dropship").lower()
            offer_rows_for_product = real_offers_by_product.get(pid, [])
            internal_variants = internal_variants_by_product.get(pid, [])
            verified_stock_rows = [
                (offer, verification, supplier)
                for offer, verification, supplier in offer_rows_for_product
                if (
                    verification is not None
                    and bool(verification.stock_known)
                    and offer.stock_qty is not None
                )
            ]

            stock_applicable = fulfillment_mode in {"dropship", "stocked"}
            internal_stock_ambiguous = False
            evidence_times: list[datetime] = []
            if fulfillment_mode == "dropship":
                observed_stock = (
                    max(int(offer.stock_qty or 0) for offer, _, _ in verified_stock_rows)
                    if verified_stock_rows else None
                )
                for offer, verification, _ in verified_stock_rows:
                    for candidate in (
                        offer.last_synced_at,
                        verification.verified_at if verification else None,
                        verification.updated_at if verification else None,
                    ):
                        if candidate is not None:
                            evidence_times.append(candidate)
            elif fulfillment_mode == "stocked":
                # Existing marketplace stock mutation is product/listing scoped.
                # Only a single canonical active variant may drive it safely.
                internal_stock_ambiguous = len(internal_variants) != 1
                profile = internal_variants[0] if len(internal_variants) == 1 else None
                observed_stock = (
                    max(
                        0,
                        int(profile.fulfillment_stock_qty or 0)
                        - int(profile.fulfillment_reserved_qty or 0),
                    )
                    if profile is not None
                    and bool(profile.fulfillment_stock_known)
                    and profile.fulfillment_stock_qty is not None
                    else None
                )
                if profile is not None and observed_stock is not None:
                    evidence_times.append(profile.updated_at or profile.created_at)
            else:
                observed_stock = None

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

            real_offer_count = len(offer_rows_for_product) if fulfillment_mode == "dropship" else 0
            verified_stock_offer_count = (
                len(verified_stock_rows) if fulfillment_mode == "dropship" else 0
            )
            if not stock_applicable:
                risk_code = "OK"
                stock_status = "NOT_APPLICABLE"
                metrics["not_applicable"] += 1
            elif observed_stock is None:
                risk_code = "UNKNOWN"
                if fulfillment_mode == "stocked":
                    stock_status = "UNVERIFIED"
                    metrics["stock_unverified"] += 1
                else:
                    stock_status = "UNVERIFIED" if real_offer_count else "NO_OFFER"
                    if real_offer_count:
                        metrics["stock_unverified"] += 1
                    else:
                        metrics["no_supplier_offer"] += 1
                metrics["unknown_stock"] += 1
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
                and not internal_stock_ambiguous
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
            internal_cost = None
            internal_shipping = None
            if fulfillment_mode == "dropship":
                for offer, verification, supplier in offer_rows_for_product:
                    if (
                        verification is not None
                        and bool(verification.price_known)
                        and bool(verification.shipping_fee_known)
                        and offer.supply_price_krw is not None
                    ):
                        row = (
                            int(offer.supply_price_krw or 0) + int(offer.shipping_fee_krw or 0),
                            offer,
                            supplier,
                        )
                        if best_verified_cost is None or row[0] < best_verified_cost[0]:
                            best_verified_cost = row
            elif internal_variants and all(
                bool(profile.fulfillment_unit_cost_known)
                and profile.fulfillment_unit_cost_krw is not None
                and bool(profile.fulfillment_shipping_cost_known)
                and profile.fulfillment_shipping_cost_krw is not None
                for profile in internal_variants
            ):
                conservative = max(
                    internal_variants,
                    key=lambda profile: (
                        int(profile.fulfillment_unit_cost_krw or 0)
                        + int(profile.fulfillment_shipping_cost_krw or 0)
                    ),
                )
                internal_cost = int(conservative.fulfillment_unit_cost_krw or 0)
                internal_shipping = int(conservative.fulfillment_shipping_cost_krw or 0)

            all_items.append({
                "product_id": pid,
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "brand": str(product.brand or ""),
                "product_status": str(product.status or ""),
                "product_type": str(product.product_type or ""),
                "fulfillment_mode": fulfillment_mode,
                "stock_applicable": stock_applicable,
                "internal_stock_ambiguous": internal_stock_ambiguous,
                "observed_stock": observed_stock,
                "stock_verified": stock_status in {"VERIFIED", "NOT_APPLICABLE"},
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
                    if best_verified_cost else int(internal_cost or 0)
                ),
                "best_shipping_fee_krw": (
                    int(best_verified_cost[1].shipping_fee_krw or 0)
                    if best_verified_cost else int(internal_shipping or 0)
                ),
                "supplier_code": (
                    str(best_verified_cost[2].code or "")
                    if best_verified_cost else (
                        "internal" if fulfillment_mode != "dropship" else ""
                    )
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
                "stocked_multi_variant_can_auto_mutate": False,
                "non_stock_modes": ["made_to_order", "oem", "manual"],
            },
            "items": page,
            "count": len(filtered),
            "limit": page_limit,
            "offset": page_offset,
        }



def settlement_board(
    tenant_id: int,
    *,
    limit: int = 100,
    offset: int = 0,
    keyword: str = "",
    platform: str = "",
    status: str = "",
    risk: str = "",
    completeness: str = "",
) -> dict[str, Any]:
    """Return tenant P&L with explicit evidence/completeness boundaries.

    Net profit is always the ledger value: revenue minus recorded costs.
    The read model separately reports whether core cost evidence is complete so
    operators never mistake a partially attributed profit number for final truth.
    Advertising cost is intentionally shown as attributed vs zero/unattributed
    because the current ledger has no separate "confirmed no-ad-spend" fact.
    """
    ensure_os_schema()
    tid = int(tenant_id)

    with get_db() as db:
        query = (
            db.query(
                OSSettlementLine,
                OSSalesOrderItem,
                OSSalesOrder,
                OSFulfillment,
                OSProduct,
            )
            .join(
                OSSalesOrderItem,
                OSSalesOrderItem.id == OSSettlementLine.order_item_id,
            )
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .outerjoin(
                OSFulfillment,
                OSFulfillment.order_item_id == OSSalesOrderItem.id,
            )
            .outerjoin(OSProduct, OSProduct.id == OSSalesOrderItem.product_id)
            .filter(
                OSSettlementLine.tenant_id == tid,
                OSSalesOrder.tenant_id == tid,
            )
        )

        token = str(keyword or "").strip()
        if token:
            like = f"%{token}%"
            query = query.filter(
                (OSSalesOrder.external_order_id.ilike(like))
                | (OSSalesOrderItem.external_item_id.ilike(like))
                | (OSSalesOrderItem.product_name.ilike(like))
                | (OSProduct.sku.ilike(like))
                | (OSProduct.name.ilike(like))
            )

        platform_code = str(platform or "").strip().lower()
        if platform_code:
            query = query.filter(func.lower(OSSettlementLine.platform) == platform_code)

        status_code = str(status or "").strip().lower()
        if status_code:
            query = query.filter(func.lower(OSSettlementLine.status) == status_code)

        rows = (
            query
            .order_by(OSSettlementLine.updated_at.desc(), OSSettlementLine.id.desc())
            .limit(10000)
            .all()
        )

        order_keys = {
            (str(line.platform or order.platform or "").lower(), str(order.external_order_id or ""))
            for line, _, order, _, _ in rows
            if str(order.external_order_id or "")
        }
        order_ids = sorted({external_order_id for _, external_order_id in order_keys})
        channel_rows = []
        if order_ids:
            channel_rows = db.query(OSChannelSettlement).filter(
                OSChannelSettlement.external_order_id.in_(order_ids)
            ).all()

        channel_exact: dict[tuple[str, str, str], OSChannelSettlement] = {}
        channel_by_order: dict[tuple[str, str], list[OSChannelSettlement]] = {}
        for channel in channel_rows:
            key = (
                str(channel.platform or "").lower(),
                str(channel.external_order_id or ""),
            )
            if key not in order_keys:
                continue
            channel_by_order.setdefault(key, []).append(channel)
            external_item_id = str(channel.external_item_id or "")
            if external_item_id:
                channel_exact[(key[0], key[1], external_item_id)] = channel

        offer_ids = sorted({
            int(
                (fulfillment.supplier_offer_id if fulfillment else None)
                or item.supplier_offer_id
                or 0
            )
            for _, item, _, fulfillment, _ in rows
            if int(
                (fulfillment.supplier_offer_id if fulfillment else None)
                or item.supplier_offer_id
                or 0
            ) > 0
        })
        verification_by_offer: dict[int, OSOfferVerification] = {}
        supplier_by_offer: dict[int, str] = {}
        if offer_ids:
            offer_rows = (
                db.query(OSSupplierOffer, OSOfferVerification, OSSupplier)
                .outerjoin(
                    OSOfferVerification,
                    OSOfferVerification.offer_id == OSSupplierOffer.id,
                )
                .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
                .filter(OSSupplierOffer.id.in_(offer_ids))
                .all()
            )
            for offer, verification, supplier in offer_rows:
                if verification is not None:
                    verification_by_offer[int(offer.id)] = verification
                supplier_by_offer[int(offer.id)] = str(supplier.code or "")

        metrics = {
            "lines": len(rows),
            "gross_revenue_krw": 0,
            "supply_cost_krw": 0,
            "platform_fee_krw": 0,
            "shipping_cost_krw": 0,
            "ad_cost_krw": 0,
            "return_cost_krw": 0,
            "tax_cost_krw": 0,
            "other_cost_krw": 0,
            "net_profit_krw": 0,
            "confirmed_net_profit_krw": 0,
            "settled_lines": 0,
            "finalized_lines": 0,
            "provisional_lines": 0,
            "core_complete_lines": 0,
            "cost_incomplete_lines": 0,
            "negative_lines": 0,
            "ad_attributed_lines": 0,
            "missing_settlement_items": 0,
        }
        all_items: list[dict[str, Any]] = []

        for line, item, order, fulfillment, product in rows:
            gross = int(line.gross_revenue_krw or 0)
            supply = int(line.supply_cost_krw or 0)
            fee = int(line.platform_fee_krw or 0)
            shipping = int(line.shipping_cost_krw or 0)
            ad = int(line.ad_cost_krw or 0)
            returns = int(line.return_cost_krw or 0)
            tax = int(line.tax_cost_krw or 0)
            other = int(line.other_cost_krw or 0)
            profit = int(line.net_profit_krw or 0)
            margin_rate = (profit / gross) if gross > 0 else 0.0
            line_status = str(line.status or "").lower()
            settlement_stage = str(line.settlement_stage or "estimated").lower()
            ad_status = str(line.ad_cost_attribution_status or "unattributed").lower()
            is_finalized = bool(line.is_finalized and settlement_stage == "confirmed")
            settled_like = line_status in {"settled", "adjusted"}

            platform_name = str(line.platform or order.platform or "").lower()
            external_order_id = str(order.external_order_id or "")
            external_item_id = str(item.external_item_id or "")
            exact_channel = channel_exact.get(
                (platform_name, external_order_id, external_item_id)
            )
            order_channel_rows = channel_by_order.get(
                (platform_name, external_order_id), []
            )
            channel = exact_channel or (
                order_channel_rows[0] if len(order_channel_rows) == 1 else None
            )

            offer_id = int(
                (fulfillment.supplier_offer_id if fulfillment else None)
                or item.supplier_offer_id
                or 0
            )
            verification = verification_by_offer.get(offer_id)

            revenue_known = gross > 0
            fulfillment_mode = str(
                (fulfillment.fulfillment_mode if fulfillment else None)
                or item.fulfillment_mode
                or (product.fulfillment_mode if product else None)
                or "dropship"
            ).lower()
            if fulfillment_mode == "dropship":
                supply_cost_known = bool(
                    supply > 0
                    or (
                        verification is not None
                        and bool(verification.price_known)
                    )
                )
                shipping_cost_known = bool(
                    shipping > 0
                    or (
                        verification is not None
                        and bool(verification.shipping_fee_known)
                    )
                )
            else:
                supply_cost_known = bool(
                    fulfillment is not None and fulfillment.supply_cost_known
                )
                shipping_cost_known = bool(
                    fulfillment is not None and fulfillment.shipping_cost_known
                )
            platform_fee_known = bool(channel is not None or fee > 0)

            missing_costs: list[str] = []
            if not revenue_known:
                missing_costs.append("revenue")
            if not supply_cost_known:
                missing_costs.append("supply_cost")
            if not shipping_cost_known:
                missing_costs.append("shipping_cost")
            if not platform_fee_known:
                missing_costs.append("platform_fee")

            core_complete = not missing_costs
            ad_attributed = ad_status == "attributed"
            if core_complete:
                metrics["core_complete_lines"] += 1
            else:
                metrics["cost_incomplete_lines"] += 1
            if profit < 0:
                metrics["negative_lines"] += 1
            if ad_attributed:
                metrics["ad_attributed_lines"] += 1

            if not core_complete:
                risk_code = "COST_GAP"
            elif profit < 0:
                risk_code = "NEGATIVE"
            elif not is_finalized:
                risk_code = "PROVISIONAL"
            else:
                risk_code = "OK"

            if not core_complete:
                confidence = "LOW"
            elif is_finalized:
                confidence = "FINAL"
            elif settled_like:
                confidence = "CORE_COMPLETE"
            else:
                confidence = "PROVISIONAL"

            metrics["gross_revenue_krw"] += gross
            metrics["supply_cost_krw"] += supply
            metrics["platform_fee_krw"] += fee
            metrics["shipping_cost_krw"] += shipping
            metrics["ad_cost_krw"] += ad
            metrics["return_cost_krw"] += returns
            metrics["tax_cost_krw"] += tax
            metrics["other_cost_krw"] += other
            metrics["net_profit_krw"] += profit
            if settled_like:
                metrics["settled_lines"] += 1
            if is_finalized:
                metrics["finalized_lines"] += 1
                metrics["confirmed_net_profit_krw"] += profit
            else:
                metrics["provisional_lines"] += 1

            all_items.append({
                "settlement_line_id": int(line.id),
                "order_item_id": int(item.id),
                "order_id": int(order.id),
                "product_id": int(item.product_id) if item.product_id else None,
                "sku": str(product.sku or "") if product else "",
                "platform": platform_name,
                "external_order_id": external_order_id,
                "external_item_id": external_item_id,
                "product_name": str(item.product_name or (product.name if product else "") or ""),
                "quantity": max(1, int(item.quantity or 1)),
                "order_status": str(order.status or ""),
                "status": line_status,
                "gross_revenue_krw": gross,
                "supply_cost_krw": supply,
                "platform_fee_krw": fee,
                "shipping_cost_krw": shipping,
                "ad_cost_krw": ad,
                "return_cost_krw": returns,
                "tax_cost_krw": tax,
                "other_cost_krw": other,
                "total_cost_krw": supply + fee + shipping + ad + returns + tax + other,
                "net_profit_krw": profit,
                "margin_rate": margin_rate,
                "revenue_known": revenue_known,
                "supply_cost_known": supply_cost_known,
                "shipping_cost_known": shipping_cost_known,
                "platform_fee_known": platform_fee_known,
                "core_cost_complete": core_complete,
                "missing_costs": missing_costs,
                "ad_cost_attributed": ad_attributed,
                "ad_cost_status": ad_status.upper(),
                "settlement_stage": settlement_stage,
                "is_finalized": is_finalized,
                "channel_settlement_linked": channel is not None,
                "supplier_offer_id": offer_id or None,
                "fulfillment_mode": fulfillment_mode,
                "supplier_code": (
                    str(fulfillment.supplier_code or "")
                    if fulfillment and fulfillment.supplier_code
                    else supplier_by_offer.get(offer_id, "")
                ),
                "fulfillment_status": (
                    str(fulfillment.status or "") if fulfillment else ""
                ),
                "profit_confidence": confidence,
                "risk": risk_code,
                "settled_at": line.settled_at,
                "finalized_at": line.finalized_at,
                "ordered_at": order.ordered_at,
                "updated_at": line.updated_at,
                "profit_scope_note": (
                    "순이익은 현재 원장에 기록된 비용 기준입니다. "
                    "광고비는 not_run / unattributed / attributed 상태를 분리하며, "
                    "confirmed는 모든 Truth Gate가 충족된 경우에만 표시합니다."
                ),
            })

        missing_query = (
            db.query(func.count(OSSalesOrderItem.id))
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .outerjoin(
                OSSettlementLine,
                OSSettlementLine.order_item_id == OSSalesOrderItem.id,
            )
            .filter(
                OSSalesOrder.tenant_id == tid,
                OSSettlementLine.id.is_(None),
                OSSalesOrder.status != "cancelled",
                OSSalesOrderItem.status != "cancelled",
            )
        )
        if platform_code:
            missing_query = missing_query.filter(
                func.lower(OSSalesOrder.platform) == platform_code
            )
        metrics["missing_settlement_items"] = int(missing_query.scalar() or 0)

        gross_total = int(metrics["gross_revenue_krw"])
        metrics["margin_rate"] = (
            int(metrics["net_profit_krw"]) / gross_total
            if gross_total > 0 else 0.0
        )
        metrics["total_cost_krw"] = (
            int(metrics["supply_cost_krw"])
            + int(metrics["platform_fee_krw"])
            + int(metrics["shipping_cost_krw"])
            + int(metrics["ad_cost_krw"])
            + int(metrics["return_cost_krw"])
            + int(metrics["tax_cost_krw"])
            + int(metrics["other_cost_krw"])
        )
        metrics["core_complete_rate"] = (
            int(metrics["core_complete_lines"]) / int(metrics["lines"])
            if int(metrics["lines"]) > 0 else 0.0
        )

        risk_filter = str(risk or "").strip().upper()
        completeness_filter = str(completeness or "").strip().upper()
        filtered = []
        for row in all_items:
            if risk_filter and str(row["risk"]) != risk_filter:
                continue
            if completeness_filter == "COMPLETE" and not row["core_cost_complete"]:
                continue
            if completeness_filter == "INCOMPLETE" and row["core_cost_complete"]:
                continue
            filtered.append(row)

        platform_totals: dict[str, dict[str, Any]] = {}
        for row in filtered:
            key = str(row["platform"] or "unknown")
            entry = platform_totals.setdefault(key, {
                "platform": key,
                "lines": 0,
                "gross_revenue_krw": 0,
                "total_cost_krw": 0,
                "net_profit_krw": 0,
                "negative_lines": 0,
                "cost_incomplete_lines": 0,
            })
            entry["lines"] += 1
            entry["gross_revenue_krw"] += int(row["gross_revenue_krw"])
            entry["total_cost_krw"] += int(row["total_cost_krw"])
            entry["net_profit_krw"] += int(row["net_profit_krw"])
            if row["risk"] == "NEGATIVE":
                entry["negative_lines"] += 1
            if not row["core_cost_complete"]:
                entry["cost_incomplete_lines"] += 1
        platforms = []
        for entry in platform_totals.values():
            gross_value = int(entry["gross_revenue_krw"])
            entry["margin_rate"] = (
                int(entry["net_profit_krw"]) / gross_value
                if gross_value > 0 else 0.0
            )
            platforms.append(entry)
        platforms.sort(key=lambda row: str(row["platform"]))

        page_offset = max(0, int(offset))
        page_limit = max(1, min(int(limit), 500))
        page = filtered[page_offset:page_offset + page_limit]

        return {
            "metrics": metrics,
            "policy": {
                "profit_scope": "ledger_recorded_costs",
                "core_complete_requires": [
                    "revenue",
                    "supply_cost",
                    "shipping_cost",
                    "platform_fee",
                ],
                "ad_zero_is_ambiguous": False,
                "ad_attribution_states": ["not_run", "unattributed", "attributed"],
                "final_profit_supported": True,
                "final_profit_claimed": int(metrics["finalized_lines"]) > 0,
            },
            "platforms": platforms,
            "items": page,
            "count": len(filtered),
            "limit": page_limit,
            "offset": page_offset,
        }
