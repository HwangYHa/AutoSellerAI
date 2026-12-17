"""Supplier cost-integrity guards.

Supplier APIs/payment providers often return one total charged amount. The
canonical fulfillment model stores supply cost and supplier shipping separately,
so a total must never overwrite supply_cost_krw or shipping would be counted
twice in settlement.
"""
from __future__ import annotations

from typing import Any


AMOUNT_MISMATCH_CODE = "SUPPLIER_AMOUNT_MISMATCH"


def preserve_approved_cost_split(
    fulfillment: Any,
    *,
    expected_supply_krw: int,
    expected_shipping_krw: int,
    actual_total_krw: int = 0,
    source: str = "supplier",
) -> bool:
    """Keep the approved cost split and flag an observed total mismatch.

    Returns True when the supplier-observed total differs from the approved
    supply + shipping total. A mismatch is reviewable evidence, not a reason to
    pretend the already-created supplier order failed.
    """
    supply = max(0, int(expected_supply_krw or 0))
    shipping = max(0, int(expected_shipping_krw or 0))
    actual = max(0, int(actual_total_krw or 0))
    expected_total = supply + shipping

    fulfillment.supply_cost_krw = supply
    fulfillment.shipping_cost_krw = shipping

    mismatch = actual > 0 and actual != expected_total
    if mismatch:
        fulfillment.failure_code = AMOUNT_MISMATCH_CODE
        fulfillment.failure_message = (
            f"{source} 실제 총액 {actual:,}원 != "
            f"승인 공급가+배송비 {expected_total:,}원 "
            f"(공급가 {supply:,}원 + 배송비 {shipping:,}원)"
        )[:1000]
    elif str(getattr(fulfillment, "failure_code", "") or "") == AMOUNT_MISMATCH_CODE:
        fulfillment.failure_code = ""
        fulfillment.failure_message = ""

    return mismatch
