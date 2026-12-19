"""Conservative supplier offer matching: never turn a similarity score into proof."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Mapping


@dataclass(frozen=True)
class Decision:
    status: str  # EXACT, REVIEW, REJECT
    reasons: tuple[str, ...]
    landed_cost_krw: int | None = None


def normalize(value: Any) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or "")).casefold()).strip()


def _code(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", normalize(value))


def _positive_price(value: Any) -> int | None:
    try:
        price = Decimal(str(value))
        if not price.is_finite() or price <= 0 or price != price.to_integral_value():
            return None
        return int(price)
    except (ValueError, TypeError, ArithmeticError):
        return None


def evaluate(master: Mapping[str, Any], candidate: Mapping[str, Any]) -> Decision:
    """EXACT requires a verified common identity and matching variant/packaging.

    Missing facts are unknown, never interpreted as zero. This only decides eligibility
    for linking a candidate; external writes, inventory changes and purchasing remain
    behind separate approval/verification gates.
    """
    reasons: list[str] = []
    if normalize(master.get("fulfillment_mode", "dropship")) != "dropship":
        return Decision("REJECT", ("NOT_DROPSHIP",))
    if not candidate.get("online_sale_allowed", False):
        return Decision("REVIEW", ("ONLINE_SALE_PERMISSION_UNVERIFIED",))
    moq = candidate.get("moq")
    if not isinstance(moq, int) or isinstance(moq, bool) or moq < 1:
        return Decision("REVIEW", ("MOQ_UNKNOWN",))
    # User requests ability to order one unit. MOQ > 1 is ineligible.
    if moq != 1:
        return Decision("REJECT", ("MOQ_EXCEEDS_ONE",))

    sku = _code(master.get("manufacturer_code"))
    external_code = _code(candidate.get("manufacturer_code"))
    barcode = _code(master.get("barcode"))
    external_barcode = _code(candidate.get("barcode"))
    shared_identity = bool((sku and sku == external_code) or (barcode and barcode == external_barcode))
    if not shared_identity:
        reasons.append("IDENTITY_NOT_VERIFIED")
    for field in ("option_key", "model", "pack_size", "unit"):
        a, b = normalize(master.get(field)), normalize(candidate.get(field))
        if not a or not b:
            reasons.append(f"{field.upper()}_UNKNOWN")
        elif a != b:
            return Decision("REJECT", (f"{field.upper()}_MISMATCH",))
    if normalize(master.get("name")) != normalize(candidate.get("name")):
        reasons.append("NAME_REQUIRES_REVIEW")
    if not master.get("image_verified") or not candidate.get("image_verified"):
        reasons.append("IMAGE_NOT_VERIFIED")

    price = _positive_price(candidate.get("supply_price_krw"))
    shipping = candidate.get("shipping_fee_krw")
    try:
        shipping_dec = Decimal(str(shipping))
        shipping_valid = shipping_dec.is_finite() and shipping_dec >= 0 and shipping_dec == shipping_dec.to_integral_value()
    except (ValueError, TypeError, ArithmeticError):
        shipping_valid = False
    if price is None or not shipping_valid:
        reasons.append("LANDED_COST_UNKNOWN")
    if candidate.get("stock_known") is not True or not isinstance(candidate.get("stock_qty"), int):
        reasons.append("STOCK_UNKNOWN")
    elif candidate["stock_qty"] <= 0:
        return Decision("REJECT", ("OUT_OF_STOCK",))
    if candidate.get("variant_identity_verified") is not True:
        reasons.append("VARIANT_NOT_VERIFIED")
    if reasons:
        return Decision("REVIEW", tuple(reasons))
    return Decision("EXACT", (), price + int(shipping_dec))


def select_cheapest_verified(master: Mapping[str, Any], candidates: list[Mapping[str, Any]]) -> tuple[Mapping[str, Any] | None, list[Decision]]:
    """Only strict EXACT offers compete; tie-break deterministically by supplier/code."""
    decisions = [evaluate(master, candidate) for candidate in candidates]
    eligible = [
        (decision.landed_cost_krw, normalize(candidate.get("supplier_code")), normalize(candidate.get("supplier_product_id")), candidate)
        for candidate, decision in zip(candidates, decisions)
        if decision.status == "EXACT" and decision.landed_cost_krw is not None
    ]
    eligible.sort(key=lambda item: (item[0], item[1], item[2]))
    return (eligible[0][3] if eligible else None), decisions
