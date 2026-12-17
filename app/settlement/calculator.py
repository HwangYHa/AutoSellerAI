"""정산 계산 엔진 — 모든 화폐 계산은 정수 KRW + basis points를 사용한다."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP


PLATFORM_FEE_BPS: dict[str, dict[str, int]] = {
    "coupang": {
        "default": 1080,
        "food": 1080,
        "fashion": 1080,
        "digital": 1080,
        "beauty": 1080,
        "sports": 1080,
    },
    "smartstore": {
        "default": 350,
        "fashion_clothes": 300,
        "fashion_accessories": 300,
        "digital_appliances": 270,
        "food": 200,
        "sports": 350,
        "beauty": 350,
        "living": 400,
    },
}
# Backward-compatible display rates. Never use these floats for KRW arithmetic.
PLATFORM_FEE_RATES = {
    platform: {key: bps / 10_000 for key, bps in rates.items()}
    for platform, rates in PLATFORM_FEE_BPS.items()
}

SETTLEMENT_CYCLES: dict[str, str] = {
    "coupang": "주 2회 (화·금 정산)",
    "smartstore": "월 2회 (매월 1일·16일 정산)",
}
DEFAULT_SHIPPING_FEE = 3_000


def _krw(value: int | float | Decimal) -> int:
    """Normalize external numeric input to integer KRW with HALF_UP rounding."""
    return int(Decimal(str(value or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _rate_to_bps(value: int | float | Decimal) -> int:
    return int(
        (Decimal(str(value)) * Decimal("10000")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def _bps_amount(amount_krw: int, bps: int) -> int:
    """Round amount*bps/10000 to nearest KRW, half up."""
    if amount_krw >= 0:
        return (amount_krw * bps + 5_000) // 10_000
    return -(((-amount_krw) * bps + 5_000) // 10_000)


def _divide_half_up(numerator: int, denominator: int) -> int:
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    if numerator >= 0:
        return (numerator + denominator // 2) // denominator
    return -(((-numerator) + denominator // 2) // denominator)


@dataclass
class OrderProfit:
    platform: str
    quantity: int
    unit_sale_price: int
    unit_supply_price: int

    gross_revenue: int
    supply_cost: int
    platform_fee: int
    net_shipping_cost: int
    ad_cost: int
    return_cost: int

    gross_profit: int
    vat_output: int
    vat_input: int
    vat_payable: int
    net_profit: int
    margin_rate: float

    platform_fee_rate: float
    platform_fee_bps: int


def calculate_order_profit(
    platform: str,
    unit_sale_price: int | float,
    unit_supply_price: int | float,
    quantity: int = 1,
    shipping_fee_paid: int | float = DEFAULT_SHIPPING_FEE,
    shipping_fee_charged: int | float = 0,
    platform_fee_rate: float | None = None,
    category_key: str = "default",
    ad_cost: int | float = 0,
    return_cost: int | float = 0,
) -> OrderProfit:
    """주문 순이익을 정수 원화로 계산한다."""
    qty = max(1, int(quantity))
    sale_unit = _krw(unit_sale_price)
    supply_unit = _krw(unit_supply_price)
    shipping_paid = _krw(shipping_fee_paid)
    shipping_charged = _krw(shipping_fee_charged)
    ad = _krw(ad_cost)
    returns = _krw(return_cost)

    if platform_fee_rate is None:
        rates = PLATFORM_FEE_BPS.get(platform, {})
        fee_bps = int(rates.get(category_key, rates.get("default", 1080)))
    else:
        fee_bps = _rate_to_bps(platform_fee_rate)

    gross_revenue = sale_unit * qty
    supply_cost = supply_unit * qty
    platform_fee = _bps_amount(gross_revenue, fee_bps)
    net_shipping_cost = max(0, shipping_paid - shipping_charged)

    gross_profit = (
        gross_revenue
        - supply_cost
        - platform_fee
        - net_shipping_cost
        - ad
        - returns
    )

    # VAT-inclusive amount: VAT portion = gross / 11.
    vat_output = _divide_half_up(gross_revenue, 11)
    vat_input = _divide_half_up(supply_cost, 11)
    vat_payable = max(0, vat_output - vat_input)

    net_profit = gross_profit - vat_payable
    margin_rate = net_profit / gross_revenue if gross_revenue > 0 else 0.0

    return OrderProfit(
        platform=platform,
        quantity=qty,
        unit_sale_price=sale_unit,
        unit_supply_price=supply_unit,
        gross_revenue=gross_revenue,
        supply_cost=supply_cost,
        platform_fee=platform_fee,
        net_shipping_cost=net_shipping_cost,
        ad_cost=ad,
        return_cost=returns,
        gross_profit=gross_profit,
        vat_output=vat_output,
        vat_input=vat_input,
        vat_payable=vat_payable,
        net_profit=net_profit,
        margin_rate=margin_rate,
        platform_fee_rate=fee_bps / 10_000,
        platform_fee_bps=fee_bps,
    )


@dataclass
class PeriodSummary:
    order_count: int = 0
    gross_revenue: int = 0
    supply_cost: int = 0
    platform_fee: int = 0
    shipping_cost: int = 0
    ad_cost: int = 0
    return_cost: int = 0
    vat_payable: int = 0
    net_profit: int = 0

    @property
    def margin_rate(self) -> float:
        return self.net_profit / self.gross_revenue if self.gross_revenue > 0 else 0.0


def aggregate_orders(orders: list[dict]) -> PeriodSummary:
    s = PeriodSummary()
    for row in orders:
        s.order_count += int(row.get("quantity", 1) or 1)
        s.gross_revenue += _krw(row.get("gross_revenue", 0))
        s.supply_cost += _krw(row.get("supply_cost", 0))
        s.platform_fee += _krw(row.get("platform_fee", 0))
        s.shipping_cost += _krw(row.get("net_shipping_cost", 0))
        s.ad_cost += _krw(row.get("ad_cost", 0))
        s.return_cost += _krw(row.get("return_cost", 0))
        s.vat_payable += _krw(row.get("vat_payable", 0))
        s.net_profit += _krw(row.get("net_profit", 0))
    return s


def next_settlement_date(platform: str, from_date: date | None = None) -> str:
    today = from_date or date.today()
    if platform == "coupang":
        wd = today.weekday()
        days_to_tue = (1 - wd) % 7 or 7
        days_to_fri = (4 - wd) % 7 or 7
        days = min(days_to_tue, days_to_fri)
        target = date.fromordinal(today.toordinal() + days)
        return target.strftime("%Y-%m-%d (화·금)")
    if platform == "smartstore":
        if today.day < 16:
            target = today.replace(day=16)
        elif today.month == 12:
            target = today.replace(year=today.year + 1, month=1, day=1)
        else:
            target = today.replace(month=today.month + 1, day=1)
        return target.strftime("%Y-%m-%d (1일·16일)")
    return "미확인"
