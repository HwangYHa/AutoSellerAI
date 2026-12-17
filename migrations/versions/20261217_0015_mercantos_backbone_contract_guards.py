"""MercantOS backbone contract guards

Revision ID: 20261217_0015
Revises: 20261217_0014
Create Date: 2026-12-17

Adds non-destructive CHECK constraints and nullability after the expand/backfill
phase. Legacy compatibility columns remain in place.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0015"
down_revision: Union[str, None] = "20261217_0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table_name: str) -> dict[str, dict]:
    return {row["name"]: row for row in sa.inspect(op.get_bind()).get_columns(table_name)}


def _check_names(table_name: str) -> set[str]:
    return {
        str(row.get("name") or "")
        for row in sa.inspect(op.get_bind()).get_check_constraints(table_name)
    }


def _ensure_check(table_name: str, name: str, condition: str) -> None:
    if name in _check_names(table_name):
        return
    with op.batch_alter_table(table_name) as batch:
        batch.create_check_constraint(name, condition)


def _set_not_null(table_name: str, column_name: str) -> None:
    row = _columns(table_name).get(column_name)
    if not row or not bool(row.get("nullable", True)):
        return
    with op.batch_alter_table(table_name) as batch:
        batch.alter_column(
            column_name,
            existing_type=row["type"],
            existing_nullable=True,
            nullable=False,
        )


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "os_products" in tables and "attributes_json" in _columns("os_products"):
        bind.execute(sa.text(
            "UPDATE os_products SET attributes_json = '{}' WHERE attributes_json IS NULL"
        ))
        _set_not_null("os_products", "attributes_json")

    if "os_product_variants" in tables and "option_values_json" in _columns("os_product_variants"):
        bind.execute(sa.text(
            "UPDATE os_product_variants SET option_values_json = '{}' WHERE option_values_json IS NULL"
        ))
        _set_not_null("os_product_variants", "option_values_json")

    if "os_supplier_offers" in tables:
        bind.execute(sa.text(
            "UPDATE os_supplier_offers SET moq = 1 WHERE moq IS NULL OR moq < 1"
        ))
        _ensure_check(
            "os_supplier_offers",
            "ck_os_supplier_offers_supply_price_positive_or_unknown",
            "supply_price_krw IS NULL OR supply_price_krw > 0",
        )
        _ensure_check(
            "os_supplier_offers",
            "ck_os_supplier_offers_shipping_fee_nonnegative_or_unknown",
            "shipping_fee_krw IS NULL OR shipping_fee_krw >= 0",
        )
        _ensure_check(
            "os_supplier_offers",
            "ck_os_supplier_offers_stock_nonnegative_or_unknown",
            "stock_qty IS NULL OR stock_qty >= 0",
        )
        _ensure_check(
            "os_supplier_offers",
            "ck_os_supplier_offers_moq_positive",
            "moq >= 1",
        )

    if "os_offer_verifications" in tables:
        _ensure_check(
            "os_offer_verifications",
            "ck_os_offer_verifications_verification_status_valid",
            "verification_status IN ('unverified','verified','needs_review','stale','invalidated')",
        )

    if "os_sales_order_items" in tables:
        bind.execute(sa.text(
            "UPDATE os_sales_order_items SET line_gross_krw = "
            "CAST(unit_sale_price_krw AS BIGINT) * CAST(quantity AS BIGINT) "
            "WHERE line_gross_krw IS NULL"
        ))
        _set_not_null("os_sales_order_items", "line_gross_krw")
        _ensure_check(
            "os_sales_order_items",
            "ck_os_sales_order_items_quantity_positive",
            "quantity > 0",
        )
        _ensure_check(
            "os_sales_order_items",
            "ck_os_sales_order_items_line_gross_nonnegative",
            "line_gross_krw >= 0",
        )

    if "os_approval_requests" in tables:
        _ensure_check(
            "os_approval_requests",
            "ck_os_approval_requests_planner_mode_valid",
            "planner_mode IN ('llm','deterministic')",
        )

    if "os_settlement_lines" in tables:
        _ensure_check(
            "os_settlement_lines",
            "ck_os_settlement_lines_ad_attribution_valid",
            "ad_cost_attribution_status IN ('not_run','unattributed','attributed')",
        )
        _ensure_check(
            "os_settlement_lines",
            "ck_os_settlement_lines_settlement_stage_valid",
            "settlement_stage IN ('estimated','confirmed')",
        )
        _ensure_check(
            "os_settlement_lines",
            "ck_os_settlement_lines_finalized_requires_confirmed",
            "NOT is_finalized OR settlement_stage = 'confirmed'",
        )
        _ensure_check(
            "os_settlement_lines",
            "ck_os_settlement_lines_finalized_financials_complete",
            "NOT is_finalized OR ("
            "gross_sales_krw IS NOT NULL AND "
            "supply_cost_krw IS NOT NULL AND "
            "platform_fee_krw IS NOT NULL AND "
            "supplier_shipping_krw IS NOT NULL AND "
            "ad_cost_attribution_status <> 'unattributed' AND "
            "net_profit_krw = gross_sales_krw - supply_cost_krw - "
            "platform_fee_krw - supplier_shipping_krw - ad_cost_krw - "
            "return_cost_krw - tax_cost_krw - other_cost_krw"
            ")",
        )

    if "os_learning_signals" in tables:
        bind.execute(sa.text(
            "UPDATE os_learning_signals SET metrics_json = '{}' WHERE metrics_json IS NULL"
        ))
        bind.execute(sa.text(
            "UPDATE os_learning_signals SET created_at = observed_at WHERE created_at IS NULL"
        ))
        _set_not_null("os_learning_signals", "metrics_json")
        _set_not_null("os_learning_signals", "created_at")

    if "os_outbox_events" in tables:
        _ensure_check(
            "os_outbox_events",
            "ck_os_outbox_events_dangerous_queue_consistent",
            "NOT is_dangerous OR queue_name = 'dangerous'",
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    checks = {
        "os_outbox_events": ["ck_os_outbox_events_dangerous_queue_consistent"],
        "os_settlement_lines": [
            "ck_os_settlement_lines_finalized_financials_complete",
            "ck_os_settlement_lines_finalized_requires_confirmed",
            "ck_os_settlement_lines_settlement_stage_valid",
            "ck_os_settlement_lines_ad_attribution_valid",
        ],
        "os_approval_requests": ["ck_os_approval_requests_planner_mode_valid"],
        "os_sales_order_items": [
            "ck_os_sales_order_items_line_gross_nonnegative",
            "ck_os_sales_order_items_quantity_positive",
        ],
        "os_offer_verifications": ["ck_os_offer_verifications_verification_status_valid"],
        "os_supplier_offers": [
            "ck_os_supplier_offers_moq_positive",
            "ck_os_supplier_offers_stock_nonnegative_or_unknown",
            "ck_os_supplier_offers_shipping_fee_nonnegative_or_unknown",
            "ck_os_supplier_offers_supply_price_positive_or_unknown",
        ],
    }
    for table_name, names in checks.items():
        if table_name not in tables:
            continue
        existing = _check_names(table_name)
        for name in names:
            if name in existing:
                with op.batch_alter_table(table_name) as batch:
                    batch.drop_constraint(name, type_="check")
