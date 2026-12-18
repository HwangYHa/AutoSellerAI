"""Template-aware approved marketplace listing executor.

The legacy Product table remains the physical uploader source for compatibility, but
all reusable channel-template values are merged immediately before the external API
call. Explicit product values always win.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import Listing as LegacyListing, Product as LegacyProduct, get_db
from app.integrations.marketplaces import get_marketplace_adapter
from app.os.approvals import execute_idempotent
from app.os.bridge import migrate_legacy_to_os
from app.os.commerce_automation import apply_channel_template
from app.os.models import (
    OSApprovalRequest,
    OSListing,
    OSProduct,
    OSProductVariant,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.ports import ListingPublishCommand
from app.os.schema import ensure_os_schema
from app.os.state import LISTING_STATES, transition_status


def _legacy_payload(p: LegacyProduct) -> dict[str, Any]:
    def loads(value: str, default):
        try:
            parsed = json.loads(value or "")
            return parsed if parsed is not None else default
        except Exception:
            return default
    return {
        "sku": p.sku,
        "name": p.name,
        "sell_price": int(p.sell_price or 0),
        "supply_price": int(p.supply_price or 0),
        "category": p.category,
        "brand": p.brand,
        "origin": p.origin,
        "material": p.material,
        "images": loads(p.images, []),
        "detail_images": loads(p.detail_images, []),
        "options": loads(p.options, []),
        "detail_html": p.detail_html or "",
        "shipping_fee": 3000,
        "return_fee": 3000,
    }


def _canonical_publish_payload(db, listing: OSListing, legacy: LegacyProduct) -> dict[str, Any]:
    """Build publish facts from the canonical model; never invent stock=999."""
    product = db.get(OSProduct, int(listing.product_id))
    if product is None:
        raise ValueError("Canonical 상품을 찾을 수 없습니다.")

    mode = str(product.fulfillment_mode or "dropship").strip().lower()
    payload = _legacy_payload(legacy)
    payload["fulfillment_mode"] = mode
    payload["sell_price"] = int(listing.sale_price_krw or payload.get("sell_price") or 0)

    if mode == "dropship":
        rows = (
            db.query(OSSupplierOffer, OSOfferVerification)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .filter(
                OSSupplierOffer.product_id == int(product.id),
                OSSupplierOffer.status == "active",
            )
            .all()
        )
        ready = [
            (offer, verification)
            for offer, verification in rows
            if verification is not None
            and verification.dropship_order_ready()
            and offer.supply_price_krw is not None
            and offer.shipping_fee_krw is not None
            and offer.stock_qty is not None
        ]
        if not ready:
            raise ValueError(
                "위탁 상품 등록 차단: 공급가·배송비·재고·MOQ·옵션 식별이 검증된 SupplierOffer가 없습니다."
            )
        offer, _ = min(
            ready,
            key=lambda row: (
                int(row[0].supply_price_krw or 0) + int(row[0].shipping_fee_krw or 0),
                int(row[0].id),
            ),
        )
        payload["supply_price"] = int(offer.supply_price_krw or 0)
        payload["stock"] = max(0, int(offer.stock_qty or 0))
        payload["stock_source"] = "verified_supplier_offer"
        payload["supplier_offer_id"] = int(offer.id)
        return payload

    variants = (
        db.query(OSProductVariant)
        .filter(
            OSProductVariant.product_id == int(product.id),
            OSProductVariant.status == "active",
        )
        .order_by(OSProductVariant.id.asc())
        .all()
    )
    if not variants:
        raise ValueError("비위탁 상품 등록 차단: 활성 상품 옵션이 없습니다.")

    if not all(
        bool(row.fulfillment_unit_cost_known)
        and row.fulfillment_unit_cost_krw is not None
        for row in variants
    ):
        raise ValueError("비위탁 상품 등록 차단: 옵션별 원가가 모두 확인되지 않았습니다.")

    if not all(
        bool(row.fulfillment_stock_known)
        and row.fulfillment_stock_qty is not None
        for row in variants
    ):
        raise ValueError(
            "비위탁 상품 등록 차단: 판매채널에 보낼 재고/판매가능수량이 확인되지 않았습니다."
        )

    available_by_variant = [
        max(
            0,
            int(row.fulfillment_stock_qty or 0)
            - int(row.fulfillment_reserved_qty or 0),
        )
        for row in variants
    ]

    options = payload.get("options") or []
    values_list = [
        list(option.get("values") or [])
        for option in options[:2]
        if isinstance(option, dict)
    ]
    option_combination_count = 0
    if len(values_list) == 1:
        option_combination_count = len(values_list[0])
    elif len(values_list) == 2:
        option_combination_count = len(values_list[0]) * len(values_list[1])

    if option_combination_count and option_combination_count != len(available_by_variant):
        raise ValueError(
            "비위탁 상품 등록 차단: Canonical 옵션 수와 판매채널 옵션 조합 수가 일치하지 않습니다."
        )

    payload["stock"] = sum(available_by_variant)
    payload["stock_by_variant"] = available_by_variant
    payload["stock_source"] = "internal_fulfillment_profile"
    payload["supply_price"] = max(
        int(row.fulfillment_unit_cost_krw or 0)
        for row in variants
    )
    payload["fulfillment_profile_variant_count"] = len(variants)
    return payload


def execute_listing_publish_v2(approval_id: int, *, actor: str = "worker") -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        approval = db.query(OSApprovalRequest).filter_by(id=int(approval_id)).first()
        if not approval or approval.action_type != "marketplace.publish":
            return {"ok": False, "error": "상품등록 승인이 아닙니다."}
        if approval.status not in {"approved", "consumed"}:
            return {"ok": False, "error": f"먼저 승인해야 합니다. 현재 상태: {approval.status}"}
        try:
            payload = json.loads(approval.payload_json or "{}")
        except Exception:
            return {"ok": False, "error": "승인 payload 손상"}
        platform = str(payload.get("platform") or "").lower()
        listing = db.query(OSListing).filter_by(id=int(payload.get("listing_id") or 0)).first()
        legacy = db.query(LegacyProduct).filter_by(id=int(payload.get("legacy_product_id") or 0)).first()
        if not listing or not legacy:
            return {"ok": False, "error": "Listing 또는 원본 Product가 없습니다."}
        account_key = str(listing.account_key or "default")
        legacy_product_id = int(legacy.id)
        try:
            # Truth checks run before the irreversible publishing state transition.
            # A rejected preflight must leave the Listing reviewable/retryable.
            base_product = _canonical_publish_payload(db, listing, legacy)
        except ValueError as exc:
            listing.error = str(exc)[:1000]
            db.commit()
            return {"ok": False, "error": str(exc), "code": "PUBLISH_TRUTH_BLOCKED"}
        transition_status(
            db,
            listing,
            LISTING_STATES,
            "publishing",
            entity_type="listing",
            actor=actor,
            reason="approved marketplace publish execution started",
            metadata={"approval_id": int(approval_id), "platform": platform},
        )
        db.commit()

    prepared = apply_channel_template(base_product, platform)

    def executor() -> dict[str, Any]:
        adapter = get_marketplace_adapter(platform, account_key=account_key)
        result = adapter.publish(
            ListingPublishCommand(
                product_id=int(payload["product_id"]),
                platform=platform,
                payload=prepared,
            )
        )
        if not result.ok or not result.external_product_id:
            raise RuntimeError(result.error or f"{platform} 상품등록 실패")
        external_id = str(result.external_product_id)
        with get_db() as db:
            row = LegacyListing(
                product_id=legacy_product_id,
                platform=platform,
                platform_id=external_id,
                status="success",
            )
            db.add(row)
            product = db.query(LegacyProduct).filter_by(id=legacy_product_id).first()
            if product:
                product.status = "listed"
            db.commit()
        return {
            "platform": platform,
            "status": "success",
            "platform_id": external_id,
            "template_id": prepared.get("channel_template_id"),
            "template_name": prepared.get("channel_template_name", ""),
            "adapter": type(adapter).__name__,
        }

    result = execute_idempotent(
        action_type="marketplace.publish",
        entity_type="listing",
        entity_id=str(payload["listing_id"]),
        payload={**payload, "template_id": prepared.get("channel_template_id")},
        executor=executor,
        approval_id=int(approval_id),
        require_approval=True,
        actor=actor,
    )
    with get_db() as db:
        listing = db.query(OSListing).filter_by(id=int(payload["listing_id"])).first()
        if listing:
            if result.get("ok"):
                response = result.get("response") or {}
                transition_status(
                    db,
                    listing,
                    LISTING_STATES,
                    "active",
                    entity_type="listing",
                    actor=actor,
                    reason="marketplace publish succeeded",
                    metadata={"approval_id": int(approval_id), "platform": platform},
                )
                listing.external_product_id = str(response.get("platform_id") or listing.external_product_id or "")
                listing.error = ""
                listing.last_synced_at = datetime.utcnow()
            else:
                transition_status(
                    db,
                    listing,
                    LISTING_STATES,
                    "failed",
                    entity_type="listing",
                    actor=actor,
                    reason="marketplace publish failed",
                    metadata={"approval_id": int(approval_id), "platform": platform},
                )
                listing.error = str(result.get("error") or "")[:1000]
            db.commit()
    if result.get("ok"):
        migrate_legacy_to_os()
    return result
