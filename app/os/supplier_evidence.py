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


def _ownerclan_option_identity(raw: dict[str, Any]) -> tuple[bool, list[dict[str, Any]]]:
    options = raw.get("options")
    if not isinstance(options, list) or not options:
        return True, []
    rows = [row for row in options if isinstance(row, dict)]
    verified = len(rows) == len(options) and all(
        bool(str(row.get("key") or "").strip()) for row in rows
    )
    return verified, rows


def _option_values(option: dict[str, Any]) -> dict[str, str]:
    values: dict[str, str] = {}
    for attr in option.get("optionAttributes") or []:
        if not isinstance(attr, dict):
            continue
        name = str(attr.get("name") or "옵션").strip()
        value = str(attr.get("value") or "").strip()
        if value:
            values[name] = value
    return values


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
        "online_sale_allowed_known": False,
        "online_sale_allowed": None,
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
        variant_identity_verified, _ = _ownerclan_option_identity(raw)
        online_value = raw.get("openmarketSellable")
        online_known = isinstance(online_value, bool)
        evidence.update({
            "stock_known": stock_known,
            "stock_qty": stock_value,
            "shipping_fee_known": shipping_value is not None and shipping_value >= 0,
            "shipping_fee_krw": shipping_value if shipping_value is not None and shipping_value >= 0 else None,
            # boxQuantity is deliberately not interpreted as MOQ. The official
            # API exposes the field, but its semantics are not documented as a
            # minimum-order constraint.
            "moq_known": moq_value is not None and moq_value >= 1,
            "moq": moq_value if moq_value is not None and moq_value >= 1 else None,
            "variant_identity_verified": variant_identity_verified,
            "online_sale_allowed_known": online_known,
            "online_sale_allowed": bool(online_value) if online_known else None,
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


def commercial_evidence_for_offer(
    product: NormalizedProduct,
    supplier_variant_id: str = "",
) -> dict[str, Any]:
    """Return product or exact supplier-variant commercial evidence."""
    evidence = dict(candidate_evidence(product))
    variant_id = str(supplier_variant_id or "").strip()
    supplier = str(product.supplier_id or "").strip().lower()
    evidence["variant_match_found"] = not bool(variant_id)

    if supplier != "ownerclan" or not variant_id or variant_id == "__default__":
        return evidence

    raw = product.raw_data if isinstance(product.raw_data, dict) else {}
    options = raw.get("options")
    if not isinstance(options, list):
        evidence.update({
            "price_known": False,
            "supply_price_krw": None,
            "stock_known": False,
            "stock_qty": None,
            "variant_identity_verified": False,
            "variant_match_found": False,
        })
        return evidence

    match = next(
        (
            option for option in options
            if isinstance(option, dict)
            and str(option.get("key") or "").strip() == variant_id
        ),
        None,
    )
    if match is None:
        evidence.update({
            "price_known": False,
            "supply_price_krw": None,
            "stock_known": False,
            "stock_qty": None,
            "variant_identity_verified": False,
            "variant_match_found": False,
        })
        return evidence

    try:
        price = int(
            Decimal(str(match.get("price"))).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
    except (TypeError, ValueError, ArithmeticError):
        price = 0
    try:
        stock = int(match.get("quantity"))
    except (TypeError, ValueError):
        stock = -1

    evidence.update({
        "price_known": price > 0,
        "supply_price_krw": price if price > 0 else None,
        "stock_known": stock >= 0,
        "stock_qty": stock if stock >= 0 else None,
        "variant_identity_verified": True,
        "variant_match_found": True,
    })
    return evidence


def catalog_item_from_candidate(product: NormalizedProduct) -> SupplierCatalogItem:
    evidence = candidate_evidence(product)
    variants: tuple[SupplierCatalogVariant, ...] = ()

    raw = product.raw_data if isinstance(product.raw_data, dict) else {}
    if str(product.supplier_id or "").strip().lower() == "ownerclan":
        identity_verified, option_rows = _ownerclan_option_identity(raw)
        if option_rows and identity_verified:
            built: list[SupplierCatalogVariant] = []
            for option in option_rows:
                option_id = str(option.get("key") or "").strip()
                option_values = _option_values(option)
                try:
                    price = int(Decimal(str(option.get("price"))).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    ))
                except (TypeError, ValueError, ArithmeticError):
                    price = 0
                try:
                    stock = int(option.get("quantity"))
                except (TypeError, ValueError):
                    stock = -1
                built.append(SupplierCatalogVariant(
                    supplier_variant_id=option_id,
                    option_key=f"ownerclan:{option_id}",
                    option_values=option_values,
                    supply_price_krw=price if price > 0 else None,
                    stock_qty=stock if stock >= 0 else None,
                    status="active",
                    raw=option,
                ))
            variants = tuple(built)
        elif product.options:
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
    elif product.options:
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
        online_sale_allowed=(
            bool(evidence["online_sale_allowed"])
            if evidence["online_sale_allowed_known"]
            else None
        ),
        authenticity_evidence_available=None,
        verification_source=f"{product.supplier_id}:live-detail",
        verification_note=(
            "Supplier live detail observation. Only raw-response-backed facts are "
            "known; adapter compatibility defaults remain unknown."
        ),
        variants=variants,
        raw=product.raw_data if isinstance(product.raw_data, dict) else {},
    )
