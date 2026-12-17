"""Deterministic order-item mapping reconciliation.

Only unambiguous local identities are auto-linked. Ambiguous mappings stay
unresolved and surface an explicit exception code instead of guessing.
"""
from __future__ import annotations

from typing import Any

from app.db import get_db
from app.os.models import (
    OSListing,
    OSListingVariant,
    OSProduct,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


MAPPING_EXCEPTION_CODES = {
    "UNLINKED_PRODUCT",
    "UNLINKED_LISTING",
    "UNLINKED_LISTING_VARIANT",
    "UNLINKED_SUPPLIER_OFFER",
    "UNVERIFIED_SUPPLIER_OFFER",
}


def mapping_assessment(
    item: OSSalesOrderItem,
    *,
    offer_verification: OSOfferVerification | None = None,
    fulfillment_mode: str | None = None,
) -> dict[str, Any]:
    score = 0
    issues: list[str] = []

    if item.product_id:
        score += 25
    else:
        issues.append("UNLINKED_PRODUCT")

    if item.listing_id:
        score += 20
    elif item.product_id:
        issues.append("UNLINKED_LISTING")

    if item.listing_variant_id:
        score += 25
    elif item.listing_id:
        issues.append("UNLINKED_LISTING_VARIANT")

    mode = str(fulfillment_mode or item.fulfillment_mode or "dropship").strip().lower()
    if mode != "dropship":
        # SupplierOffer is intentionally not part of non-dropship identity.
        score += 30
    elif item.supplier_offer_id:
        if offer_verification and offer_verification.dropship_order_ready():
            score += 30
        else:
            score += 10
            issues.append("UNVERIFIED_SUPPLIER_OFFER")
    elif item.product_id:
        issues.append("UNLINKED_SUPPLIER_OFFER")

    primary = issues[0] if issues else ""
    return {
        "mapping_score": max(0, min(100, int(score))),
        "mapping_ready": score == 100 and not issues,
        "mapping_exception_code": primary,
        "mapping_issues": issues,
    }


def _verified_offer(db, offer_id: int | None) -> tuple[OSSupplierOffer | None, OSOfferVerification | None]:
    if not offer_id:
        return None, None
    row = (
        db.query(OSSupplierOffer, OSOfferVerification)
        .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
        .filter(OSSupplierOffer.id == int(offer_id))
        .first()
    )
    return row if row else (None, None)


def _candidate_listings(db, *, item: OSSalesOrderItem, order: OSSalesOrder) -> list[OSListing]:
    if not item.product_id:
        return []
    query = db.query(OSListing).filter(
        OSListing.tenant_id == int(order.tenant_id),
        OSListing.product_id == int(item.product_id),
        OSListing.platform == str(order.platform or ""),
    )
    account_key = str(order.account_key or "")
    if account_key:
        query = query.filter(OSListing.account_key == account_key)
    return query.order_by(OSListing.id.asc()).all()


def _candidate_listing_variants(
    db,
    *,
    item: OSSalesOrderItem,
    listing: OSListing,
) -> list[OSListingVariant]:
    exact = (
        db.query(OSListingVariant)
        .filter(
            OSListingVariant.listing_id == int(listing.id),
            OSListingVariant.external_item_id == str(item.external_item_id or ""),
        )
        .order_by(OSListingVariant.id.asc())
        .all()
    )
    if exact:
        return exact
    if item.variant_id:
        by_variant = (
            db.query(OSListingVariant)
            .filter(
                OSListingVariant.listing_id == int(listing.id),
                OSListingVariant.variant_id == int(item.variant_id),
            )
            .order_by(OSListingVariant.id.asc())
            .all()
        )
        if by_variant:
            return by_variant
    return (
        db.query(OSListingVariant)
        .filter(OSListingVariant.listing_id == int(listing.id))
        .order_by(OSListingVariant.id.asc())
        .all()
    )


def _candidate_verified_offers(
    db,
    *,
    item: OSSalesOrderItem,
    listing_variant: OSListingVariant | None,
) -> list[tuple[OSSupplierOffer, OSOfferVerification]]:
    variant_id = (
        int(listing_variant.variant_id)
        if listing_variant and listing_variant.variant_id
        else int(item.variant_id or 0)
    )
    query = (
        db.query(OSSupplierOffer, OSOfferVerification)
        .join(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
        .filter(
            OSSupplierOffer.product_id == int(item.product_id or 0),
            OSSupplierOffer.status == "active",
        )
    )
    if variant_id:
        query = query.filter(OSSupplierOffer.variant_id == variant_id)
    else:
        query = query.filter(OSSupplierOffer.variant_id.is_(None))

    rows = query.order_by(OSSupplierOffer.id.asc()).all()
    return [
        (offer, verification)
        for offer, verification in rows
        if verification.dropship_order_ready()
        and verification.stock_known
        and offer.stock_qty is not None
        and int(offer.stock_qty) > 0
        and offer.supply_price_krw is not None
        and offer.shipping_fee_krw is not None
    ]


def reconcile_order_item_mappings(
    *,
    tenant_id: int = 1,
    limit: int = 1000,
) -> dict[str, Any]:
    """Fill only deterministic mappings and mark unresolved mapping exceptions."""
    ensure_os_schema()
    stats = {
        "items": 0,
        "listing_linked": 0,
        "listing_variant_linked": 0,
        "supplier_offer_linked": 0,
        "mapping_ready": 0,
        "mapping_exception": 0,
        "ambiguous": 0,
    }

    with get_db() as db:
        rows = (
            db.query(OSSalesOrderItem, OSSalesOrder)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(OSSalesOrder.tenant_id == int(tenant_id))
            .order_by(OSSalesOrderItem.id.desc())
            .limit(max(1, min(int(limit), 5000)))
            .all()
        )

        for item, order in rows:
            stats["items"] += 1

            listing = db.get(OSListing, int(item.listing_id)) if item.listing_id else None
            if listing is None and item.product_id:
                candidates = _candidate_listings(db, item=item, order=order)
                if len(candidates) == 1:
                    listing = candidates[0]
                    item.listing_id = int(listing.id)
                    stats["listing_linked"] += 1
                elif len(candidates) > 1:
                    stats["ambiguous"] += 1

            listing_variant = (
                db.get(OSListingVariant, int(item.listing_variant_id))
                if item.listing_variant_id else None
            )
            if listing_variant is None and listing is not None:
                candidates = _candidate_listing_variants(db, item=item, listing=listing)
                if len(candidates) == 1:
                    listing_variant = candidates[0]
                    item.listing_variant_id = int(listing_variant.id)
                    if not item.variant_id and listing_variant.variant_id:
                        item.variant_id = int(listing_variant.variant_id)
                    stats["listing_variant_linked"] += 1
                elif len(candidates) > 1:
                    stats["ambiguous"] += 1

            product = db.get(OSProduct, int(item.product_id)) if item.product_id else None
            fulfillment_mode = str(
                item.fulfillment_mode
                or (product.fulfillment_mode if product else None)
                or "dropship"
            ).strip().lower()
            item.fulfillment_mode = fulfillment_mode

            offer, verification = _verified_offer(db, item.supplier_offer_id)
            offer_ready = bool(
                offer
                and verification
                and verification.dropship_order_ready()
                and verification.stock_known
                and offer.stock_qty is not None
                and int(offer.stock_qty) > 0
            )

            # Never silently replace an already-linked supplier offer. A changed
            # supplier choice must go through supplier.offer.switch Approval.
            if fulfillment_mode == "dropship" and not item.supplier_offer_id:
                if listing_variant and listing_variant.active_supplier_offer_id:
                    active_offer, active_verification = _verified_offer(
                        db, int(listing_variant.active_supplier_offer_id)
                    )
                    if (
                        active_offer
                        and active_verification
                        and active_verification.dropship_order_ready()
                        and active_verification.stock_known
                        and active_offer.stock_qty is not None
                        and int(active_offer.stock_qty) > 0
                    ):
                        item.supplier_offer_id = int(active_offer.id)
                        offer, verification = active_offer, active_verification
                        offer_ready = True
                        stats["supplier_offer_linked"] += 1

                if not item.supplier_offer_id and item.product_id:
                    candidates = _candidate_verified_offers(
                        db,
                        item=item,
                        listing_variant=listing_variant,
                    )
                    if len(candidates) == 1:
                        offer, verification = candidates[0]
                        item.supplier_offer_id = int(offer.id)
                        if listing_variant and not listing_variant.active_supplier_offer_id:
                            listing_variant.active_supplier_offer_id = int(offer.id)
                        offer_ready = True
                        stats["supplier_offer_linked"] += 1
                    elif len(candidates) > 1:
                        stats["ambiguous"] += 1

            assessment = mapping_assessment(
                item,
                offer_verification=(
                    verification if fulfillment_mode == "dropship" and offer_ready else None
                ),
                fulfillment_mode=fulfillment_mode,
            )
            existing_code = str(item.exception_code or "")
            if not existing_code or existing_code in MAPPING_EXCEPTION_CODES:
                item.exception_code = str(assessment["mapping_exception_code"] or "")

            if assessment["mapping_ready"]:
                stats["mapping_ready"] += 1
            else:
                stats["mapping_exception"] += 1

        db.commit()

    return {"ok": True, "tenant_id": int(tenant_id), **stats}
