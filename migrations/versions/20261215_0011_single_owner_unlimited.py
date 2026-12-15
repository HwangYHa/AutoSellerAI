"""Remove SaaS plan and quota metering for single-owner unlimited mode

Revision ID: 20261215_0011
Revises: 20261214_0010
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261215_0011"
down_revision: Union[str, None] = "20261214_0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    if "os_tenant_usage_daily" in tables:
        op.drop_table("os_tenant_usage_daily")

    columns = {row["name"] for row in inspector.get_columns("os_tenants")}
    if "plan_code" in columns:
        indexes = {row["name"] for row in inspector.get_indexes("os_tenants")}
        with op.batch_alter_table("os_tenants") as batch:
            if "ix_os_tenants_plan_code" in indexes:
                batch.drop_index("ix_os_tenants_plan_code")
            batch.drop_column("plan_code")


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {row["name"] for row in inspector.get_columns("os_tenants")}
    if "plan_code" not in columns:
        with op.batch_alter_table("os_tenants") as batch:
            batch.add_column(
                sa.Column(
                    "plan_code",
                    sa.String(50),
                    nullable=False,
                    server_default="owner",
                )
            )

    tables = set(inspector.get_table_names())
    if "os_tenant_usage_daily" not in tables:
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
            "ix_os_tenant_usage_daily_lookup",
            "os_tenant_usage_daily",
            ["tenant_id", "usage_date", "metric"],
        )
