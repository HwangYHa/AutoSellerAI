"""Durable exact-match advertising cost observations

Revision ID: 20261217_0019_ad_cost_observations
Revises: 20261217_0018_learning_supplier_feedback
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0019_ad_cost_observations"
down_revision: Union[str, None] = "20261217_0018_learning_supplier_feedback"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_ad_cost_observations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("os_tenants.id", ondelete="CASCADE"),
            nullable=False,
            server_default="1",
        ),
        sa.Column("platform", sa.String(40), nullable=False),
        sa.Column("account_key", sa.String(80), nullable=False, server_default="default"),
        sa.Column("source_key", sa.String(220), nullable=False),
        sa.Column("observation_type", sa.String(20), nullable=False, server_default="spend"),
        sa.Column("external_order_id", sa.String(220), nullable=False, server_default=""),
        sa.Column("external_item_id", sa.String(220), nullable=False, server_default=""),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("os_products.id", ondelete="SET NULL"), nullable=True),
        sa.Column("listing_id", sa.Integer(), sa.ForeignKey("os_listings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("amount_krw", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("attribution_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column(
            "attributed_order_item_id",
            sa.Integer(),
            sa.ForeignKey("os_sales_order_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "settlement_line_id",
            sa.Integer(),
            sa.ForeignKey("os_settlement_lines.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source_type", sa.String(60), nullable=False, server_default=""),
        sa.Column("raw_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attributed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "platform", "account_key", "source_key",
            name="uq_os_ad_cost_observation_source",
        ),
        sa.CheckConstraint("amount_krw >= 0", name="ck_os_ad_cost_observation_amount_nonnegative"),
        sa.CheckConstraint(
            "observation_type IN ('spend', 'not_run')",
            name="ck_os_ad_cost_observation_type",
        ),
        sa.CheckConstraint(
            "attribution_status IN ('pending', 'attributed', 'ambiguous', 'unmatched')",
            name="ck_os_ad_cost_observation_status",
        ),
        sa.CheckConstraint(
            "(observation_type = 'not_run' AND amount_krw = 0) OR "
            "(observation_type = 'spend' AND amount_krw > 0)",
            name="ck_os_ad_cost_observation_amount_semantics",
        ),
    )
    for name in (
        "tenant_id", "platform", "account_key", "observation_type",
        "external_order_id", "external_item_id", "product_id", "listing_id",
        "attribution_status", "attributed_order_item_id", "settlement_line_id",
        "source_type", "occurred_at", "created_at",
    ):
        op.create_index(
            f"ix_os_ad_cost_observations_{name}",
            "os_ad_cost_observations",
            [name],
        )


def downgrade() -> None:
    op.drop_table("os_ad_cost_observations")
