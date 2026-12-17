"""Exact-only marketplace order item mapping.

No fuzzy product-name matching is allowed in automatic fulfillment. An item is
linked only through a unique marketplace item identity or an already-known
single-variant listing.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import or_

from app.db import get_db
from app.os.models import OSListing, OSListingVariant, OSSalesOrder, OSSalesOrderItem
from app.os.schema import ensure_os_schema


_MAPPING_EXCEPTION_CODES = {
    "UNLINKED_PRODUCT",
    "AMBIGUOUS_LISTING_VARIANT",
    "LISTING_VARIANT_NOT_FOUND",
}


def reconcile_order_item_mappings(
    *,
    tenant_id: int = 1,
    limit: int = 1000,
) -> dict[str, Any]:
    ensure_os_schema()
    max_rows = max(1, min(int(limit), 10000))

    with get_db() as db:
        ids = [
            int(row.id)
            for row in (
                db.query(OSSalesOrderItem)
                .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
                .filter(
                    OSSalesOrder.tenant_id == int(tenant_id),
                    or_(
                        OSSalesOrderItem.product_id.is_(None),
                        OSSalesOrderItem.listing_variant_id.is_(None),
                        OSSalesOrderItem.exception_code.in_(sorted(_MAPPING_EXCEPTION_CODES)),
                    ),
                )
                .order_by(OSSalesOrderItem.id.asc())
                .limit(max_rows)
                .all()
            )
        ]

    stats: dict[str, Any] = {
        "ok": True,
        "tenant_id": int(tenant_id),
        "scanned": len(ids),
        "mapped": 0,
        "already_complete": 0,
        "ambiguous": 0,
        "unmatched": 0,
        "details": [],
    }

    for item_id in ids:
        with get_db() as db:
            item = db.get(OSSalesOrderItem, int(item_id))
            order = db.get(OSSalesOrder, int(item.order_id)) if item else None
            if item is None or order is None or int(order.tenant_id or 1) != int(tenant_id):
                continue

            if item.product_id and item.listing_variant_id and item.listing_id:
                stats["already_complete"] += 1
                continue

            candidates = (
                db.query(OSListingVariant, OSListing)
                .join(OSListing, OSListing.id == OSListingVariant.listing_id)
                .filter(
                    OSListing.tenant_id == int(tenant_id),
                    OSListing.platform == str(order.platform or ""),
                    OSListing.account_key == str(order.account_key or "default"),
                    OSListingVariant.external_item_id == str(item.external_item_id or ""),
                )
                .all()
            )

            match_source = "external_item_id"
            if len(candidates) == 0 and item.listing_id:
                fallback = (
                    db.query(OSListingVariant, OSListing)
                    .join(OSListing, OSListing.id == OSListingVariant.listing_id)
                    .filter(
                        OSListing.id == int(item.listing_id),
                        OSListing.tenant_id == int(tenant_id),
                        OSListing.platform == str(order.platform or ""),
                        OSListing.account_key == str(order.account_key or "default"),
                    )
                    .all()
                )
                if len(fallback) == 1:
                    candidates = fallback
                    match_source = "single_variant_listing"

            if len(candidates) > 1:
                item.status = "exception"
                item.exception_code = "AMBIGUOUS_LISTING_VARIANT"
                db.commit()
                stats["ambiguous"] += 1
                stats["details"].append({
                    "order_item_id": int(item.id),
                    "external_item_id": str(item.external_item_id or ""),
                    "status": "ambiguous",
                    "candidate_count": len(candidates),
                })
                continue

            if not candidates:
                if not item.product_id:
                    item.status = "exception"
                    item.exception_code = "UNLINKED_PRODUCT"
                elif not item.listing_variant_id:
                    item.exception_code = "LISTING_VARIANT_NOT_FOUND"
                db.commit()
                stats["unmatched"] += 1
                stats["details"].append({
                    "order_item_id": int(item.id),
                    "external_item_id": str(item.external_item_id or ""),
                    "status": "unmatched",
                })
                continue

            listing_variant, listing = candidates[0]
            item.listing_id = int(listing.id)
            item.listing_variant_id = int(listing_variant.id)
            item.product_id = int(listing.product_id)
            item.variant_id = (
                int(listing_variant.variant_id)
                if listing_variant.variant_id is not None
                else item.variant_id
            )
            if listing_variant.active_supplier_offer_id:
                item.supplier_offer_id = int(listing_variant.active_supplier_offer_id)

            if str(item.exception_code or "") in _MAPPING_EXCEPTION_CODES:
                item.exception_code = ""
                if item.status == "exception":
                    item.status = "new"

            db.commit()
            stats["mapped"] += 1
            stats["details"].append({
                "order_item_id": int(item.id),
                "listing_id": int(listing.id),
                "listing_variant_id": int(listing_variant.id),
                "product_id": int(listing.product_id),
                "variant_id": int(listing_variant.variant_id) if listing_variant.variant_id else None,
                "supplier_offer_id": (
                    int(listing_variant.active_supplier_offer_id)
                    if listing_variant.active_supplier_offer_id else None
                ),
                "status": "mapped",
                "match_source": match_source,
            })

    return stats
