"""Read model for marketplace-product -> real supplier mapping readiness."""
from __future__ import annotations

from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.models import OSListing, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


def _is_placeholder_supplier(code: str) -> bool:
    token = str(code or "").strip().lower()
    return (
        token.endswith("_import")
        or token.startswith("coupang_import")
        or token.startswith("smartstore_import")
        or token.startswith("market_clone_")
    )


def supplier_mapping_board(
    tenant_id: int,
    *,
    status: str = "",
    keyword: str = "",
    limit: int = 300,
    offset: int = 0,
) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)

    with get_db() as db:
        query = db.query(OSProduct).filter(OSProduct.tenant_id == tid)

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
            .all()
        )
        product_ids = [int(row.id) for row in products]
        if not product_ids:
            return {
                "metrics": {
                    "products": 0,
                    "needs_supplier_mapping": 0,
                    "needs_verification": 0,
                    "ready": 0,
                    "no_offer": 0,
                    "not_required": 0,
                },
                "items": [],
                "count": 0,
                "limit": max(1, min(int(limit), 500)),
                "offset": max(0, int(offset)),
            }

        listings = (
            db.query(OSListing)
            .filter(
                OSListing.tenant_id == tid,
                OSListing.product_id.in_(product_ids),
            )
            .all()
        )
        listings_by_product: dict[int, list[OSListing]] = {}
        for row in listings:
            listings_by_product.setdefault(int(row.product_id), []).append(row)

        offer_rows = (
            db.query(OSSupplierOffer, OSSupplier, OSOfferVerification)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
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
        offers_by_product: dict[int, list[tuple[OSSupplierOffer, OSSupplier, OSOfferVerification | None]]] = {}
        for offer, supplier, verification in offer_rows:
            offers_by_product.setdefault(int(offer.product_id), []).append(
                (offer, supplier, verification)
            )

        all_items: list[dict[str, Any]] = []
        metrics = {
            "products": 0,
            "needs_supplier_mapping": 0,
            "needs_verification": 0,
            "ready": 0,
            "no_offer": 0,
            "not_required": 0,
        }

        requested_status = str(status or "").strip().upper()

        for product in products:
            pid = int(product.id)
            product_offers = offers_by_product.get(pid, [])
            placeholder = [
                row for row in product_offers
                if _is_placeholder_supplier(str(row[1].code or ""))
            ]
            real = [
                row for row in product_offers
                if not _is_placeholder_supplier(str(row[1].code or ""))
            ]
            ready = [
                row for row in real
                if row[2] is not None
                and row[2].dropship_order_ready()
                and int(row[0].supply_price_krw or 0) > 0
                and row[0].stock_qty is not None
            ]

            fulfillment_mode = str(product.fulfillment_mode or "dropship").lower()
            if fulfillment_mode != "dropship":
                mapping_status = "NOT_REQUIRED"
            elif ready:
                mapping_status = "READY"
            elif real:
                mapping_status = "NEEDS_VERIFICATION"
            elif placeholder:
                mapping_status = "NEEDS_SUPPLIER_MAPPING"
            else:
                mapping_status = "NO_OFFER"

            metrics["products"] += 1
            if mapping_status == "NOT_REQUIRED":
                metrics["not_required"] += 1
            elif mapping_status == "READY":
                metrics["ready"] += 1
            elif mapping_status == "NEEDS_VERIFICATION":
                metrics["needs_verification"] += 1
            elif mapping_status == "NEEDS_SUPPLIER_MAPPING":
                metrics["needs_supplier_mapping"] += 1
            else:
                metrics["no_offer"] += 1

            best_real = next(
                (
                    row for row in real
                    if int(row[0].supply_price_krw or 0) > 0
                ),
                None,
            )
            channels = sorted({
                str(row.platform or "")
                for row in listings_by_product.get(pid, [])
                if str(row.platform or "")
            })
            issues: list[str] = []
            if mapping_status == "NOT_REQUIRED":
                issues.append("비위탁 상품: SupplierOffer 매핑 불필요")
            elif mapping_status == "NEEDS_SUPPLIER_MAPPING":
                issues.append("실제 도매 공급상품 연결 필요")
            elif mapping_status == "NO_OFFER":
                issues.append("SupplierOffer 없음")
            elif mapping_status == "NEEDS_VERIFICATION":
                verifications = [row[2] for row in real if row[2] is not None]
                if not verifications:
                    issues.append("공급정보 검증 레코드 없음")
                else:
                    if not any(v.price_known for v in verifications):
                        issues.append("공급가 미검증")
                    if not any(v.shipping_fee_known for v in verifications):
                        issues.append("배송비 미검증")
                    if not any(v.stock_known for v in verifications):
                        issues.append("재고 미검증")
                    if not any(v.moq_known for v in verifications):
                        issues.append("MOQ 미검증")
                    if not any(v.variant_identity_verified for v in verifications):
                        issues.append("옵션 식별 미검증")

            all_items.append({
                "product_id": pid,
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "brand": str(product.brand or ""),
                "category": str(product.category or ""),
                "product_status": str(product.status or ""),
                "fulfillment_mode": fulfillment_mode,
                "channels": channels,
                "mapping_status": mapping_status,
                "placeholder_suppliers": sorted({
                    str(supplier.code or "") for _, supplier, _ in placeholder
                }),
                "real_suppliers": sorted({
                    str(supplier.code or "") for _, supplier, _ in real
                }),
                "real_offer_count": len(real),
                "verified_ready_offer_count": len(ready),
                "best_supply_price_krw": int(best_real[0].supply_price_krw or 0) if best_real else 0,
                "stock_qty": (
                    int(best_real[0].stock_qty)
                    if best_real and best_real[0].stock_qty is not None
                    else None
                ),
                "issues": issues,
                "updated_at": product.updated_at,
            })

        filtered = [
            row for row in all_items
            if not requested_status or row["mapping_status"] == requested_status
        ]
        start = max(0, int(offset))
        page_size = max(1, min(int(limit), 500))
        page = filtered[start:start + page_size]
        return {
            "metrics": metrics,
            "items": page,
            "count": len(filtered),
            "limit": page_size,
            "offset": start,
        }
