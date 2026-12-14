"""Canonical tenant-scoped claim lifecycle

Revision ID: 20261214_0008
Revises: 20261214_0007
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_0008"
down_revision: Union[str, None] = "20261214_0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    if "os_order_claims" not in tables:
        op.create_table(
            "os_order_claims",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default="1"),
            sa.Column("order_id", sa.Integer(), sa.ForeignKey("os_sales_orders.id", ondelete="SET NULL"), nullable=True),
            sa.Column("order_item_id", sa.Integer(), sa.ForeignKey("os_sales_order_items.id", ondelete="SET NULL"), nullable=True),
            sa.Column("platform", sa.String(40), nullable=False),
            sa.Column("external_claim_id", sa.String(220), nullable=False),
            sa.Column("external_order_id", sa.String(220), nullable=False, server_default=""),
            sa.Column("external_item_id", sa.String(220), nullable=False, server_default=""),
            sa.Column("claim_type", sa.String(30), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="requested"),
            sa.Column("raw_status", sa.String(100), nullable=False, server_default=""),
            sa.Column("reason", sa.String(500), nullable=False, server_default=""),
            sa.Column("raw_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("detected_at", sa.DateTime(), nullable=False),
            sa.Column("resolved_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "tenant_id", "platform", "external_claim_id",
                name="uq_os_claim_tenant_platform_external",
            ),
        )
        for name, cols in (
            ("ix_os_order_claims_tenant_id", ["tenant_id"]),
            ("ix_os_order_claims_order_id", ["order_id"]),
            ("ix_os_order_claims_order_item_id", ["order_item_id"]),
            ("ix_os_order_claims_platform", ["platform"]),
            ("ix_os_order_claims_external_claim_id", ["external_claim_id"]),
            ("ix_os_order_claims_external_order_id", ["external_order_id"]),
            ("ix_os_order_claims_external_item_id", ["external_item_id"]),
            ("ix_os_order_claims_claim_type", ["claim_type"]),
            ("ix_os_order_claims_status", ["status"]),
            ("ix_os_order_claims_raw_status", ["raw_status"]),
            ("ix_os_order_claims_detected_at", ["detected_at"]),
            ("ix_os_order_claims_resolved_at", ["resolved_at"]),
            ("ix_os_claim_tenant_status", ["tenant_id", "status", "updated_at"]),
        ):
            op.create_index(name, "os_order_claims", cols)
        return

    with op.batch_alter_table("os_order_claims") as batch:
        batch.add_column(
            sa.Column(
                "tenant_id",
                sa.Integer(),
                nullable=False,
                server_default="1",
            )
        )
        batch.add_column(sa.Column("order_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("order_item_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("raw_status", sa.String(100), nullable=False, server_default=""))
        batch.add_column(sa.Column("resolved_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key(
            "fk_os_claim_tenant",
            "os_tenants",
            ["tenant_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_foreign_key(
            "fk_os_claim_order",
            "os_sales_orders",
            ["order_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_os_claim_order_item",
            "os_sales_order_items",
            ["order_item_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.drop_constraint("uq_os_claim_platform_external", type_="unique")
        batch.create_unique_constraint(
            "uq_os_claim_tenant_platform_external",
            ["tenant_id", "platform", "external_claim_id"],
        )
        batch.create_index("ix_os_order_claims_tenant_id", ["tenant_id"])
        batch.create_index("ix_os_order_claims_order_id", ["order_id"])
        batch.create_index("ix_os_order_claims_order_item_id", ["order_item_id"])
        batch.create_index("ix_os_order_claims_raw_status", ["raw_status"])
        batch.create_index("ix_os_order_claims_resolved_at", ["resolved_at"])
        batch.create_index(
            "ix_os_claim_tenant_status",
            ["tenant_id", "status", "updated_at"],
        )

    # Preserve the marketplace source status before canonicalizing legacy rows.
    op.execute("UPDATE os_order_claims SET raw_status = status WHERE raw_status = ''")
    op.execute(
        """
        UPDATE os_order_claims
        SET status = CASE
            WHEN UPPER(raw_status) LIKE '%COMPLETE%'
              OR UPPER(raw_status) LIKE '%COMPLETED%'
              OR UPPER(raw_status) LIKE '%FINISH%'
              OR UPPER(raw_status) LIKE '%DONE%' THEN 'completed'
            WHEN UPPER(raw_status) LIKE '%REJECT%'
              OR UPPER(raw_status) LIKE '%REFUSE%' THEN 'rejected'
            WHEN UPPER(raw_status) LIKE '%CANCELLED%'
              OR UPPER(raw_status) LIKE '%CANCELED%'
              OR UPPER(raw_status) LIKE '%WITHDRAW%' THEN 'cancelled'
            WHEN UPPER(raw_status) LIKE '%APPROV%'
              OR UPPER(raw_status) LIKE '%ACCEPT%' THEN 'approved'
            WHEN UPPER(raw_status) LIKE '%PROCESS%'
              OR UPPER(raw_status) LIKE '%PROGRESS%'
              OR UPPER(raw_status) LIKE '%RETURNING%'
              OR UPPER(raw_status) LIKE '%EXCHANGING%' THEN 'processing'
            ELSE 'requested'
        END
        """
    )

def downgrade() -> None:
    # Multiple tenants may now have identical marketplace claim IDs. Refuse to
    # silently merge data; the database will surface a uniqueness conflict.
    with op.batch_alter_table("os_order_claims") as batch:
        batch.drop_index("ix_os_claim_tenant_status")
        batch.drop_index("ix_os_order_claims_resolved_at")
        batch.drop_index("ix_os_order_claims_raw_status")
        batch.drop_index("ix_os_order_claims_order_item_id")
        batch.drop_index("ix_os_order_claims_order_id")
        batch.drop_index("ix_os_order_claims_tenant_id")
        batch.drop_constraint("uq_os_claim_tenant_platform_external", type_="unique")
        batch.create_unique_constraint(
            "uq_os_claim_platform_external",
            ["platform", "external_claim_id"],
        )
        batch.drop_constraint("fk_os_claim_order_item", type_="foreignkey")
        batch.drop_constraint("fk_os_claim_order", type_="foreignkey")
        batch.drop_constraint("fk_os_claim_tenant", type_="foreignkey")
        batch.drop_column("resolved_at")
        batch.drop_column("raw_status")
        batch.drop_column("order_item_id")
        batch.drop_column("order_id")
        batch.drop_column("tenant_id")
