"""Read-only shadow evaluation for risky commerce actions."""
from __future__ import annotations

from typing import Any

from app.db import get_db
from app.os.dangerous_guardrails import evaluate_dangerous_operation
from app.os.models import OSListing, OSListingVariant, OSSupplierOffer
from app.os.profit_simulator import simulate_listing
from app.os.quality_models import OSOfferVerification


def evaluate_shadow_action(
    *,
    tenant_id: int,
    action_type: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    action = str(action_type or "").strip()
    guardrail = evaluate_dangerous_operation(
        tenant_id=int(tenant_id),
        action_type=action,
        payload=payload,
    )
    result: dict[str, Any] = {
        "ok": True,
        "shadow": True,
        "tenant_id": int(tenant_id),
        "action_type": action,
        "guardrail": guardrail,
        "would_execute": bool(guardrail.get("allowed", True)),
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }

    if action == "marketplace.price.update":
        listing_id = int(payload.get("listing_id") or 0)
        if listing_id <= 0:
            with get_db() as db:
                query = db.query(OSListing).filter(
                    OSListing.tenant_id == int(tenant_id),
                    OSListing.platform == str(payload.get("platform") or "").lower(),
                    OSListing.external_product_id == str(payload.get("external_product_id") or ""),
                )
                account_key = str(payload.get("account_key") or "")
                if account_key:
                    query = query.filter(OSListing.account_key == account_key)
                listing = query.order_by(OSListing.id.desc()).first()
                listing_id = int(listing.id) if listing else 0
        if listing_id <= 0:
            result["would_execute"] = False
            result["error"] = "shadow 가격 시뮬레이션 대상 Listing을 찾지 못했습니다."
            return result
        try:
            result["simulation"] = simulate_listing(
                tenant_id=int(tenant_id),
                listing_id=listing_id,
                sale_price_krw=int(payload.get("price_krw") or 0),
                target_margin_bps=int(payload.get("target_margin_bps") or 3000),
                return_rate_bps=int(payload.get("return_rate_bps") or 0),
                return_cost_per_return_krw=int(payload.get("return_cost_per_return_krw") or 0),
                ad_cost_krw=int(payload.get("ad_cost_krw") or 0),
            )
        except Exception as exc:
            result["would_execute"] = False
            result["error"] = f"{type(exc).__name__}: {exc}"
        return result

    if action == "supplier.offer.switch":
        listing_variant_id = int(payload.get("listing_variant_id") or 0)
        to_offer_id = int(payload.get("to_offer_id") or 0)
        with get_db() as db:
            variant = db.get(OSListingVariant, listing_variant_id) if listing_variant_id else None
            target = (
                db.query(OSSupplierOffer, OSOfferVerification)
                .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
                .filter(OSSupplierOffer.id == to_offer_id)
                .first()
                if to_offer_id else None
            )
            if not variant or not target:
                result["would_execute"] = False
                result["error"] = "ListingVariant 또는 대상 SupplierOffer를 찾지 못했습니다."
                return result
            offer, verification = target
            ready = bool(
                verification
                and verification.dropship_order_ready()
                and verification.stock_known
                and offer.stock_qty is not None
                and int(offer.stock_qty) > 0
                and offer.supply_price_krw is not None
                and offer.shipping_fee_krw is not None
            )
            result["supplier_switch"] = {
                "listing_variant_id": int(variant.id),
                "current_offer_id": int(variant.active_supplier_offer_id or 0) or None,
                "to_offer_id": int(offer.id),
                "target_ready": ready,
                "target_stock_qty": int(offer.stock_qty) if offer.stock_qty is not None else None,
                "target_landed_cost_krw": (
                    int(offer.supply_price_krw) + int(offer.shipping_fee_krw)
                    if offer.supply_price_krw is not None and offer.shipping_fee_krw is not None
                    else None
                ),
                "verification_status": str(verification.verification_status or "") if verification else "",
            }
            if not ready:
                result["would_execute"] = False
        return result

    # Other dangerous actions receive guardrail-only shadow validation.
    return result
