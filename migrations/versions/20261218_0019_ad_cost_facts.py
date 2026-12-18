"""Add canonical advertisement cost facts

Revision ID: 20261218_0019_ad_cost_facts
Revises: 20261217_0018_fulfillment_modes
Create Date: 2026-12-18
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261218_0019_ad_cost_facts"
down_revision: Union[str, None] = "20261217_0018_fulfillment_modes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_ad_cost_facts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), server_default="1", nullable=False),
        sa.Column("fact_key", sa.String(length=200), nullable=False),
        sa.Column("platform", sa.String(length=40), nullable=False),
        sa.Column("source_type", sa.String(length=60), server_default="report", nullable=False),
        sa.Column("source_ref", sa.String(length=240), nullable=False),
        sa.Column("external_order_id", sa.String(length=220), server_default="", nullable=False),
        sa.Column("external_item_id", sa.String(length=220), server_default="", nullable=False),
        sa.Column("external_product_id", sa.String(length=220), server_default="", nullable=False),
        sa.Column("attribution_status", sa.String(length=20), server_default="unattributed", nullable=False),
        sa.Column("ad_cost_krw", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("match_status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("matched_order_item_id", sa.Integer(), nullable=True),
        sa.Column("matched_settlement_line_id", sa.Integer(), nullable=True),
        sa.Column("raw_json", sa.Text(), server_default="{}", nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("ad_cost_krw >= 0", name="ck_os_ad_cost_fact_nonnegative"),
        sa.CheckConstraint(
            "attribution_status IN ('not_run','unattributed','attributed')",
            name="ck_os_ad_cost_fact_attribution_status",
        ),
        sa.CheckConstraint(
            "(attribution_status != 'not_run') OR ad_cost_krw = 0",
            name="ck_os_ad_cost_fact_not_run_zero",
        ),
        sa.CheckConstraint(
            "match_status IN ('pending','pending_settlement','matched','unmatched','ambiguous')",
            name="ck_os_ad_cost_fact_match_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["os_tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["matched_order_item_id"],
            ["os_sales_order_items.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["matched_settlement_line_id"],
            ["os_settlement_lines.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "fact_key", name="uq_os_ad_cost_fact_tenant_key"),
    )
    op.create_index("ix_os_ad_cost_facts_tenant_id", "os_ad_cost_facts", ["tenant_id"])
    op.create_index("ix_os_ad_cost_facts_fact_key", "os_ad_cost_facts", ["fact_key"])
    op.create_index("ix_os_ad_cost_facts_platform", "os_ad_cost_facts", ["platform"])
    op.create_index("ix_os_ad_cost_facts_source_type", "os_ad_cost_facts", ["source_type"])
    op.create_index("ix_os_ad_cost_facts_source_ref", "os_ad_cost_facts", ["source_ref"])
    op.create_index("ix_os_ad_cost_facts_external_order_id", "os_ad_cost_facts", ["external_order_id"])
    op.create_index("ix_os_ad_cost_facts_external_item_id", "os_ad_cost_facts", ["external_item_id"])
    op.create_index("ix_os_ad_cost_facts_external_product_id", "os_ad_cost_facts", ["external_product_id"])
    op.create_index("ix_os_ad_cost_facts_attribution_status", "os_ad_cost_facts", ["attribution_status"])
    op.create_index("ix_os_ad_cost_facts_match_status", "os_ad_cost_facts", ["match_status"])
    op.create_index("ix_os_ad_cost_facts_matched_order_item_id", "os_ad_cost_facts", ["matched_order_item_id"])
    op.create_index("ix_os_ad_cost_facts_matched_settlement_line_id", "os_ad_cost_facts", ["matched_settlement_line_id"])
    op.create_index("ix_os_ad_cost_facts_observed_at", "os_ad_cost_facts", ["observed_at"])
    op.create_index("ix_os_ad_cost_facts_matched_at", "os_ad_cost_facts", ["matched_at"])
    op.create_index("ix_os_ad_cost_facts_created_at", "os_ad_cost_facts", ["created_at"])
    op.create_index(
        "ix_os_ad_cost_fact_match_identity",
        "os_ad_cost_facts",
        ["tenant_id", "platform", "external_order_id", "external_item_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_os_ad_cost_fact_match_identity", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_created_at", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_matched_at", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_observed_at", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_matched_settlement_line_id", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_matched_order_item_id", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_match_status", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_attribution_status", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_external_product_id", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_external_item_id", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_external_order_id", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_source_ref", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_source_type", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_platform", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_fact_key", table_name="os_ad_cost_facts")
    op.drop_index("ix_os_ad_cost_facts_tenant_id", table_name="os_ad_cost_facts")
    op.drop_table("os_ad_cost_facts")
