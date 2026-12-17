"""세금 추정 엔진 — 화폐는 정수 KRW, 세율은 basis points로 계산한다."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


# (상한, 세율 bps, 누진공제 KRW). None = no upper bound.
INCOME_TAX_BRACKETS: list[tuple[int | None, int, int]] = [
    (14_000_000, 600, 0),
    (50_000_000, 1500, 1_260_000),
    (88_000_000, 2400, 5_760_000),
    (150_000_000, 3500, 15_440_000),
    (300_000_000, 3800, 19_940_000),
    (500_000_000, 4000, 25_940_000),
    (1_000_000_000, 4200, 35_940_000),
    (None, 4500, 65_940_000),
]
LOCAL_TAX_BPS = 1000
SIMPLIFIED_EXPENSE_BPS = 7000


def _krw(value: int | float | Decimal) -> int:
    return int(Decimal(str(value or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _bps_amount(amount_krw: int, bps: int) -> int:
    if amount_krw >= 0:
        return (amount_krw * bps + 5_000) // 10_000
    return -(((-amount_krw) * bps + 5_000) // 10_000)


def _divide_half_up(numerator: int, denominator: int) -> int:
    if numerator >= 0:
        return (numerator + denominator // 2) // denominator
    return -(((-numerator) + denominator // 2) // denominator)


@dataclass
class TaxEstimate:
    year: int
    quarter: int

    gross_revenue: int
    revenue_excl_vat: int

    vat_output: int
    vat_input: int
    vat_payable: int

    taxable_income: int
    income_tax: int
    local_tax: int
    total_tax: int

    effective_rate: float


def calculate_tax(
    gross_revenue: int | float,
    supply_cost: int | float = 0,
    platform_fee: int | float = 0,
    shipping_cost: int | float = 0,
    ad_cost: int | float = 0,
    other_deductibles: int | float = 0,
    year: int = 2026,
    quarter: int = 0,
    use_simplified_rate: bool = False,
) -> TaxEstimate:
    gross = _krw(gross_revenue)
    supply = _krw(supply_cost)
    platform = _krw(platform_fee)
    shipping = _krw(shipping_cost)
    ad = _krw(ad_cost)
    other = _krw(other_deductibles)

    vat_output = _divide_half_up(gross, 11)
    revenue_excl_vat = gross - vat_output
    vat_input = _divide_half_up(supply, 11)
    vat_payable = max(0, vat_output - vat_input)

    if use_simplified_rate:
        total_expense = _bps_amount(gross, SIMPLIFIED_EXPENSE_BPS)
    else:
        total_expense = supply + platform + shipping + ad + other

    taxable_income = max(0, gross - total_expense)
    income_tax = _calc_income_tax(taxable_income)
    local_tax = _bps_amount(income_tax, LOCAL_TAX_BPS)
    total_tax = vat_payable + income_tax + local_tax
    effective_rate = total_tax / gross if gross > 0 else 0.0

    return TaxEstimate(
        year=year,
        quarter=quarter,
        gross_revenue=gross,
        revenue_excl_vat=revenue_excl_vat,
        vat_output=vat_output,
        vat_input=vat_input,
        vat_payable=vat_payable,
        taxable_income=taxable_income,
        income_tax=income_tax,
        local_tax=local_tax,
        total_tax=total_tax,
        effective_rate=effective_rate,
    )


def _calc_income_tax(taxable_income: int | float) -> int:
    taxable = _krw(taxable_income)
    for upper, rate_bps, deduction in INCOME_TAX_BRACKETS:
        if upper is None or taxable <= upper:
            return max(0, _bps_amount(taxable, rate_bps) - deduction)
    return 0


def quarterly_breakdown(annual_revenue: int | float, monthly_revenues: list[int | float]) -> list[dict]:
    _ = annual_revenue
    normalized = [_krw(value) for value in monthly_revenues]
    quarters = []
    for q in range(4):
        months = normalized[q * 3: q * 3 + 3]
        qrev = sum(months)
        if qrev <= 0:
            continue
        est = calculate_tax(qrev, year=2026, quarter=q + 1)
        quarters.append({
            "quarter": q + 1,
            "label": f"Q{q+1}",
            "months": months,
            "gross_revenue": qrev,
            "vat_payable": est.vat_payable,
            "income_tax": est.income_tax + est.local_tax,
            "total_tax": est.total_tax,
        })
    return quarters


def format_krw(amount: int | float) -> str:
    value = _krw(amount)
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:.1f}억원"
    if abs(value) >= 10_000:
        return f"{value / 10_000:.1f}만원"
    return f"{value:,}원"
