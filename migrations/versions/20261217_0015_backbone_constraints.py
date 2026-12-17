"""MercantOS commerce backbone invariant constraints.

Revision ID: 20261217_0015
Revises: 20261217_0014
Create Date: 2026-12-17
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0015"
down_revision: Union[str, None] = "20261217_0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _check_names(table: str) -> set[str]:
    inspector = sa.inspect(op.get_bind())
    if table not in set(inspector.get_table_names()):
        return set()
    return {str(row.get("name") or "") for row in inspector.get_check_constraints(table)}


def _add_check(table: str, name: str, condition: str) -> None:
    if name in _check_names(table):
        return
    with op.batch_alter_table(table) as batch:
        batch.create_check_constraint(name, condition)


def upgrade() -> None:
    _add_check(
        "os_supplier_offers",
        "ck_os_supplier_offers_offer_supply_price_nonnegative",
        "supply_price_krw IS NULL OR supply_price_krw >= 0",
    )
    _add_check(
        "os_supplier_offers",
        "ck_os_supplier_offers_offer_shipping_fee_nonnegative",
        "shipping_fee_krw IS NULL OR shipping_fee_krw >= 0",
    )
    _add_check(
        "os_supplier_offers",
        "ck_os_supplier_offers_offer_stock_nonnegative",
        "stock_qty IS NULL OR stock_qty >= 0",
    )
    _add_check(
        "os_supplier_offers",
        "ck_os_supplier_offers_offer_moq_positive",
        "moq >= 1",
    )

    _add_check(
        "os_offer_verifications",
        "ck_os_offer_verifications_offer_verification_status_valid",
        "verification_status IN ('unverified', 'needs_review', 'verified', 'stale', 'invalidated')",
    )

    _add_check(
        "os_sales_order_items",
        "ck_os_sales_order_items_order_item_quantity_positive",
        "quantity > 0",
    )
    _add_check(
        "os_sales_order_items",
        "ck_os_sales_order_items_order_item_unit_price_nonnegative",
        "unit_sale_price_krw >= 0",
    )
    _add_check(
        "os_sales_order_items",
        "ck_os_sales_order_items_order_item_line_gross_nonnegative",
        "line_gross_krw >= 0",
    )

    for name, condition in (
        (
            "ck_os_settlement_lines_settlement_stage_valid",
            "settlement_stage IN ('estimated', 'confirmed')",
        ),
        (
            "ck_os_settlement_lines_settlement_ad_attribution_valid",
            "ad_cost_attribution_status IN ('not_run', 'unattributed', 'attributed')",
        ),
        (
            "ck_os_settlement_lines_settlement_gross_nonnegative",
            "gross_revenue_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_supply_nonnegative",
            "supply_cost_krw IS NULL OR supply_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_platform_fee_nonnegative",
            "platform_fee_krw IS NULL OR platform_fee_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_shipping_nonnegative",
            "shipping_cost_krw IS NULL OR shipping_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_ad_nonnegative",
            "ad_cost_krw IS NULL OR ad_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_return_nonnegative",
            "return_cost_krw IS NULL OR return_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_tax_nonnegative",
            "tax_cost_krw IS NULL OR tax_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_other_nonnegative",
            "other_cost_krw IS NULL OR other_cost_krw >= 0",
        ),
        (
            "ck_os_settlement_lines_settlement_net_profit_formula",
            "net_profit_krw = "
            "COALESCE(gross_revenue_krw, 0) "
            "- COALESCE(supply_cost_krw, 0) "
            "- COALESCE(platform_fee_krw, 0) "
            "- COALESCE(shipping_cost_krw, 0) "
            "- COALESCE(ad_cost_krw, 0) "
            "- COALESCE(return_cost_krw, 0) "
            "- COALESCE(tax_cost_krw, 0) "
            "- COALESCE(other_cost_krw, 0)",
        ),
    ):
        _add_check("os_settlement_lines", name, condition)


def downgrade() -> None:
    # Constraints protect accounting and fulfillment truth. Expand-contract policy
    # keeps them in place on code rollback rather than weakening persisted data.
    pass
