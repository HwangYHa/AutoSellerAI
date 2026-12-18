"""Integer-KRW profitability simulator for approval and shadow-mode decisions."""
from __future__ import annotations

from typing import Any

from app.db import get_db
from app.os.models import OSListing, OSProduct, OSProductVariant, OSSupplierOffer
from app.os.quality_models import OSOfferVerification


_DEFAULT_FEE_BPS = {"coupang": 1050, "smartstore": 600}


def _ceil_div(n: int, d: int) -> int:
    if d <= 0:
        raise ValueError("분모가 0 이하입니다.")
    return (int(n) + int(d) - 1) // int(d)


def _round10(value: int) -> int:
    return ((_ceil_div(max(0, int(value)), 10)) * 10)


def simulate_profitability(
    *,
    sale_price_krw: int,
    supply_price_krw: int,
    shipping_fee_krw: int,
    platform_fee_bps: int,
    target_margin_bps: int = 3000,
    return_rate_bps: int = 0,
    return_cost_per_return_krw: int = 0,
    ad_cost_krw: int = 0,
) -> dict[str, Any]:
    sale = max(0, int(sale_price_krw))
    supply = max(0, int(supply_price_krw))
    shipping = max(0, int(shipping_fee_krw))
    fee_bps = max(0, int(platform_fee_bps))
    target_bps = max(0, int(target_margin_bps))
    return_bps = max(0, min(10_000, int(return_rate_bps)))
    return_unit = max(0, int(return_cost_per_return_krw))
    ad = max(0, int(ad_cost_krw))

    expected_return_cost = (return_unit * return_bps + 5_000) // 10_000
    fixed_cost = supply + shipping + expected_return_cost + ad
    fee = (sale * fee_bps + 5_000) // 10_000 if sale else 0
    contribution = sale - fixed_cost - fee
    margin_bps = (contribution * 10_000 // sale) if sale > 0 else 0

    bep_denominator = 10_000 - fee_bps
    target_denominator = 10_000 - fee_bps - target_bps
    bep = _round10(_ceil_div(fixed_cost * 10_000, bep_denominator)) if bep_denominator > 0 else 0
    target_price = (
        _round10(_ceil_div(fixed_cost * 10_000, target_denominator))
        if target_denominator > 0 else 0
    )

    return {
        "sale_price_krw": sale,
        "supply_price_krw": supply,
        "shipping_fee_krw": shipping,
        "platform_fee_bps": fee_bps,
        "platform_fee_krw": fee,
        "return_rate_bps": return_bps,
        "expected_return_cost_krw": expected_return_cost,
        "ad_cost_krw": ad,
        "fixed_cost_krw": fixed_cost,
        "contribution_krw": contribution,
        "margin_bps": margin_bps,
        "bep_price_krw": bep,
        "target_margin_bps": target_bps,
        "target_price_krw": target_price,
        "profitable": contribution >= 0,
        "meets_target_margin": margin_bps >= target_bps,
    }


def _verified_offer_for_listing(db, listing: OSListing) -> tuple[OSSupplierOffer, OSOfferVerification] | None:
    rows = (
        db.query(OSSupplierOffer, OSOfferVerification)
        .join(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
        .filter(
            OSSupplierOffer.product_id == int(listing.product_id),
            OSSupplierOffer.status == "active",
            OSOfferVerification.verification_status == "verified",
            OSOfferVerification.price_known.is_(True),
            OSOfferVerification.shipping_fee_known.is_(True),
            OSSupplierOffer.supply_price_krw.isnot(None),
            OSSupplierOffer.shipping_fee_krw.isnot(None),
        )
        .all()
    )
    if not rows:
        return None
    rows.sort(key=lambda row: (
        int(row[0].supply_price_krw or 10**18) + int(row[0].shipping_fee_krw or 0),
        int(row[0].id),
    ))
    return rows[0]


def simulate_listing(
    *,
    tenant_id: int,
    listing_id: int,
    sale_price_krw: int | None = None,
    target_margin_bps: int = 3000,
    return_rate_bps: int = 0,
    return_cost_per_return_krw: int = 0,
    ad_cost_krw: int = 0,
) -> dict[str, Any]:
    with get_db() as db:
        listing = db.query(OSListing).filter(
            OSListing.id == int(listing_id),
            OSListing.tenant_id == int(tenant_id),
        ).first()
        if listing is None:
            raise LookupError("Listing을 찾을 수 없습니다.")
        product = db.get(OSProduct, int(listing.product_id))
        if product is None:
            raise LookupError("Listing 상품을 찾을 수 없습니다.")
        fulfillment_mode = str(product.fulfillment_mode or "dropship").lower()
        offer = None
        verification = None
        cost_source = ""
        if fulfillment_mode == "dropship":
            selected = _verified_offer_for_listing(db, listing)
            if selected is None:
                raise ValueError("검증 완료된 공급가·배송비 SupplierOffer가 없습니다.")
            offer, verification = selected
            supply_price = int(offer.supply_price_krw or 0)
            shipping_cost = int(offer.shipping_fee_krw or 0)
            cost_source = "supplier_offer"
        else:
            profiles = db.query(OSProductVariant).filter(
                OSProductVariant.product_id == int(product.id),
                OSProductVariant.status == "active",
            ).all()
            complete = [
                profile for profile in profiles
                if bool(profile.fulfillment_unit_cost_known)
                and profile.fulfillment_unit_cost_krw is not None
                and bool(profile.fulfillment_shipping_cost_known)
                and profile.fulfillment_shipping_cost_krw is not None
            ]
            if not profiles or len(complete) != len(profiles):
                raise ValueError("비위탁 상품의 옵션별 원가·출고비가 모두 확인되지 않았습니다.")
            profile = max(
                complete,
                key=lambda row: (
                    int(row.fulfillment_unit_cost_krw or 0)
                    + int(row.fulfillment_shipping_cost_krw or 0)
                ),
            )
            supply_price = int(profile.fulfillment_unit_cost_krw or 0)
            shipping_cost = int(profile.fulfillment_shipping_cost_krw or 0)
            cost_source = "internal_profile"

        fee_bps = int(_DEFAULT_FEE_BPS.get(str(listing.platform or "").lower(), 1000))
        result = simulate_profitability(
            sale_price_krw=int(sale_price_krw if sale_price_krw is not None else listing.sale_price_krw or 0),
            supply_price_krw=supply_price,
            shipping_fee_krw=shipping_cost,
            platform_fee_bps=fee_bps,
            target_margin_bps=target_margin_bps,
            return_rate_bps=return_rate_bps,
            return_cost_per_return_krw=return_cost_per_return_krw,
            ad_cost_krw=ad_cost_krw,
        )
        return {
            "ok": True,
            "listing_id": int(listing.id),
            "platform": str(listing.platform or ""),
            "external_product_id": str(listing.external_product_id or ""),
            "fulfillment_mode": fulfillment_mode,
            "cost_source": cost_source,
            "offer_id": int(offer.id) if offer else None,
            "verification_status": (
                str(verification.verification_status or "")
                if verification else "internal_profile"
            ),
            **result,
        }
