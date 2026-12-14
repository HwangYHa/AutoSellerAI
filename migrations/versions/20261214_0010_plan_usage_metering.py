"""Commerce OS v4 SaaS plan usage metering

Revision ID: 20261214_0010
Revises: 20261214_0009
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_0010"
down_revision: Union[str, None] = "20261214_0009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_tenant_usage_daily",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "tenant_id",
            sa.Integer(),
            sa.ForeignKey("os_tenants.id", ondelete="CASCADE"),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("usage_date", sa.Date(), nullable=False),
        sa.Column("metric", sa.String(80), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "usage_date", "metric",
            name="uq_os_tenant_usage_daily_metric",
        ),
    )
    op.create_index(
        "ix_os_tenant_usage_daily_tenant_id",
        "os_tenant_usage_daily",
        ["tenant_id"],
    )
    op.create_index(
        "ix_os_tenant_usage_daily_usage_date",
        "os_tenant_usage_daily",
        ["usage_date"],
    )
    op.create_index(
        "ix_os_tenant_usage_daily_metric",
        "os_tenant_usage_daily",
        ["metric"],
    )
    op.create_index(
        "ix_os_tenant_usage_daily_lookup",
        "os_tenant_usage_daily",
        ["tenant_id", "usage_date", "metric"],
    )


def downgrade() -> None:
    op.drop_table("os_tenant_usage_daily")
