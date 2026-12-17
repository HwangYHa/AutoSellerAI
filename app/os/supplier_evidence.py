"""Shared supplier evidence normalization.

Legacy supplier adapters expose compatibility defaults for older workflows. This
module is the trust boundary for canonical MercantOS facts: only values proven by
the supplier's raw response are promoted as known.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.os.catalog_contracts import SupplierCatalogItem, SupplierCatalogVariant
from app.suppliers.base import NormalizedProduct


SUPPORTED_LIVE_SUPPLIERS = frozenset({"onchannel", "ownerclan"})


def krw_from_normalized(value: Any) -> int | None:
    try:
        amount = int(
            Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        )
    except (TypeError, ValueError, ArithmeticError):
        return None
    return amount if amount > 0 else None


def _int_if_present(raw: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key not in raw:
            continue
        value = raw.get(key)
        if value is None or value == "":
            continue
        try:
            return int(Decimal(str(value)))
        except (TypeError, ValueError, ArithmeticError):
            continue
    return None


def _ownerclan_stock_evidence(raw: dict[str, Any]) -> tuple[int | None, bool]:
    options = raw.get("options")
    if not isinstance(options, list) or not options:
        return None, False

    quantities: list[int] = []
    for option in options:
        if not isinstance(option, dict) or "quantity" not in option:
            return None, False
        try:
            value = int(option.get("quantity"))
        except (TypeError, ValueError):
            return None, False
        if value < 0:
            return None, False
        quantities.append(value)
    return sum(quantities), True


def candidate_evidence(product: NormalizedProduct) -> dict[str, Any]:
    raw = product.raw_data if isinstance(product.raw_data, dict) else {}
    supplier = str(product.supplier_id or "").strip().lower()

    price_value = krw_from_normalized(product.supply_price)
    evidence: dict[str, Any] = {
        "price_known": price_value is not None,
        "supply_price_krw": price_value,
        "stock_known": False,
        "stock_qty": None,
        "shipping_fee_known": False,
        "shipping_fee_krw": None,
        "moq_known": False,
        "moq": None,
        "variant_identity_verified": not bool(product.options),
    }

    if supplier == "ownerclan":
        stock_value, stock_known = _ownerclan_stock_evidence(raw)
        shipping_value = _int_if_present(
            raw,
            "shippingFee",
            "shipping_fee",
            "deliveryFee",
            "delivery_fee",
        )
        moq_value = _int_if_present(raw, "moq", "minimumQty", "minOrderQty")
        evidence.update({
            "stock_known": stock_known,
            "stock_qty": stock_value,
            "shipping_fee_known": shipping_value is not None and shipping_value >= 0,
            "shipping_fee_krw": shipping_value if shipping_value is not None and shipping_value >= 0 else None,
            "moq_known": moq_value is not None and moq_value >= 1,
            "moq": moq_value if moq_value is not None and moq_value >= 1 else None,
            # Current OwnerClan item query exposes option attributes but no stable
            # option identifier that can safely key an orderable variant.
            "variant_identity_verified": not bool(product.options),
        })
    elif supplier == "onchannel":
        # The current authenticated scraper can prove the displayed supply price.
        # Its stock/shipping/MOQ fields are compatibility defaults, not evidence.
        evidence.update({
            "stock_known": False,
            "stock_qty": None,
            "shipping_fee_known": False,
            "shipping_fee_krw": None,
            "moq_known": False,
            "moq": None,
            "variant_identity_verified": not bool(product.options),
        })

    return evidence


def catalog_item_from_candidate(product: NormalizedProduct) -> SupplierCatalogItem:
    evidence = candidate_evidence(product)
    variants: tuple[SupplierCatalogVariant, ...] = ()

    if product.options:
        variants = (
            SupplierCatalogVariant(
                supplier_variant_id="",
                option_key="__unverified__",
                option_values={},
                supply_price_krw=(
                    int(evidence["supply_price_krw"])
                    if evidence["price_known"] and evidence["supply_price_krw"] is not None
                    else None
                ),
                stock_qty=(
                    int(evidence["stock_qty"])
                    if evidence["stock_known"] and evidence["stock_qty"] is not None
                    else None
                ),
                status="active",
                raw={"option_groups": product.options},
            ),
        )

    return SupplierCatalogItem(
        supplier_code=str(product.supplier_id or ""),
        supplier_product_id=str(product.raw_id or ""),
        name=str(product.name or ""),
        source_url=str(product.raw_url or ""),
        brand=str(product.brand or ""),
        category=str(product.category or ""),
        origin=str(product.origin or ""),
        material=str(product.material or ""),
        images=tuple(product.images or ()),
        detail_images=tuple(product.detail_images or ()),
        supply_price_krw=(
            int(evidence["supply_price_krw"])
            if evidence["price_known"] and evidence["supply_price_krw"] is not None
            else None
        ),
        stock_qty=(
            int(evidence["stock_qty"])
            if evidence["stock_known"] and evidence["stock_qty"] is not None
            else None
        ),
        shipping_fee_krw=(
            int(evidence["shipping_fee_krw"])
            if evidence["shipping_fee_known"] and evidence["shipping_fee_krw"] is not None
            else None
        ),
        moq=(
            int(evidence["moq"])
            if evidence["moq_known"] and evidence["moq"] is not None
            else None
        ),
        lead_time_days=None,
        online_sale_allowed=None,
        authenticity_evidence_available=None,
        verification_source=f"{product.supplier_id}:live-detail",
        verification_note=(
            "Supplier live detail observation. Only raw-response-backed facts are "
            "known; adapter compatibility defaults remain unknown."
        ),
        variants=variants,
        raw=product.raw_data if isinstance(product.raw_data, dict) else {},
    )
