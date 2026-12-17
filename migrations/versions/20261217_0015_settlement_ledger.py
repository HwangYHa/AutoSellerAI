"""Append-only settlement ledger

Revision ID: 20261217_0015
Revises: 20261217_0014
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0015"
down_revision: Union[str, None] = "20261217_0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_settlement_entries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default="1"),
        sa.Column("order_item_id", sa.Integer(), sa.ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("settlement_line_id", sa.Integer(), sa.ForeignKey("os_settlement_lines.id", ondelete="SET NULL"), nullable=True),
        sa.Column("fulfillment_id", sa.Integer(), sa.ForeignKey("os_fulfillments.id", ondelete="SET NULL"), nullable=True),
        sa.Column("entry_key", sa.String(200), nullable=False),
        sa.Column("entry_type", sa.String(40), nullable=False),
        sa.Column("amount_krw", sa.BigInteger(), nullable=False),
        sa.Column("source_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("source_ref", sa.String(240), nullable=False, server_default=""),
        sa.Column("is_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("observed_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("entry_key", name="uq_os_settlement_entries_entry_key"),
    )
    for name, cols in (
        ("ix_os_settlement_entries_tenant_id", ["tenant_id"]),
        ("ix_os_settlement_entries_order_item_id", ["order_item_id"]),
        ("ix_os_settlement_entries_settlement_line_id", ["settlement_line_id"]),
        ("ix_os_settlement_entries_fulfillment_id", ["fulfillment_id"]),
        ("ix_os_settlement_entries_entry_key", ["entry_key"]),
        ("ix_os_settlement_entries_entry_type", ["entry_type"]),
        ("ix_os_settlement_entries_source_type", ["source_type"]),
        ("ix_os_settlement_entries_source_ref", ["source_ref"]),
        ("ix_os_settlement_entries_is_confirmed", ["is_confirmed"]),
        ("ix_os_settlement_entries_observed_at", ["observed_at"]),
        ("ix_os_settlement_entries_created_at", ["created_at"]),
        ("ix_os_settlement_entry_item_time", ["order_item_id", "observed_at", "id"]),
    ):
        op.create_index(name, "os_settlement_entries", cols)

    # Preserve the current P&L snapshot as unconfirmed bootstrap facts.
    entries = (
        ("sale", "gross_revenue_krw", 1),
        ("supply_cost", "supply_cost_krw", -1),
        ("platform_fee", "platform_fee_krw", -1),
        ("supplier_shipping", "shipping_cost_krw", -1),
        ("ad_cost", "ad_cost_krw", -1),
        ("return_cost", "return_cost_krw", -1),
        ("tax_cost", "tax_cost_krw", -1),
        ("other_cost", "other_cost_krw", -1),
    )
    for entry_type, column, sign in entries:
        op.execute(
            f"""
            INSERT INTO os_settlement_entries (
                tenant_id,
                order_item_id,
                settlement_line_id,
                fulfillment_id,
                entry_key,
                entry_type,
                amount_krw,
                source_type,
                source_ref,
                is_confirmed,
                metadata_json,
                observed_at,
                created_at
            )
            SELECT
                tenant_id,
                order_item_id,
                id,
                fulfillment_id,
                'backfill-' || CAST(id AS VARCHAR) || '-{entry_type}',
                '{entry_type}',
                {sign} * {column},
                'legacy_summary',
                CAST(id AS VARCHAR),
                FALSE,
                '{{}}',
                COALESCE(updated_at, created_at),
                COALESCE(created_at, updated_at)
            FROM os_settlement_lines
            WHERE {column} <> 0
            """
        )


def downgrade() -> None:
    op.drop_table("os_settlement_entries")
