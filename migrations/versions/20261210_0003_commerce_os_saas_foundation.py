"""Commerce OS v4 SaaS foundation

Revision ID: 20261210_0003
Revises: 20260814_0002
Create Date: 2026-12-10
"""
from datetime import datetime
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261210_0003"
down_revision: Union[str, None] = "20260814_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_DEFAULT_TENANT_ID = 1


def _add_tenant_column(table_name: str) -> None:
    fk_name = f"fk_{table_name}_tenant_id"
    index_name = f"ix_{table_name}_tenant_id"
    with op.batch_alter_table(table_name) as batch:
        batch.add_column(
            sa.Column(
                "tenant_id",
                sa.Integer(),
                nullable=False,
                server_default=sa.text(str(_DEFAULT_TENANT_ID)),
            )
        )
        batch.create_foreign_key(
            fk_name,
            "os_tenants",
            ["tenant_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index(index_name, ["tenant_id"])


def _drop_tenant_column(table_name: str) -> None:
    fk_name = f"fk_{table_name}_tenant_id"
    index_name = f"ix_{table_name}_tenant_id"
    with op.batch_alter_table(table_name) as batch:
        batch.drop_index(index_name)
        batch.drop_constraint(fk_name, type_="foreignkey")
        batch.drop_column("tenant_id")


def upgrade() -> None:
    op.create_table(
        "os_tenants",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("plan_code", sa.String(50), nullable=False),
        sa.Column("settings_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("slug", name="uq_os_tenants_slug"),
    )
    op.create_index("ix_os_tenants_slug", "os_tenants", ["slug"])
    op.create_index("ix_os_tenants_status", "os_tenants", ["status"])
    op.create_index("ix_os_tenants_plan_code", "os_tenants", ["plan_code"])

    tenants_table = sa.table(
        "os_tenants",
        sa.column("id", sa.Integer()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("status", sa.String()),
        sa.column("plan_code", sa.String()),
        sa.column("settings_json", sa.Text()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
    )
    now = datetime.utcnow()
    op.bulk_insert(
        tenants_table,
        [{
            "id": _DEFAULT_TENANT_ID,
            "slug": "default",
            "name": "AutoSellerAI Owner",
            "status": "active",
            "plan_code": "owner",
            "settings_json": "{}",
            "created_at": now,
            "updated_at": now,
        }],
    )

    op.create_table(
        "os_users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("email", sa.String(240), nullable=False),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("role", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("last_login_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "email", name="uq_os_users_tenant_email"),
    )
    for name in ("tenant_id", "role", "status"):
        op.create_index(f"ix_os_users_{name}", "os_users", [name])

    op.create_table(
        "os_marketplace_accounts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("platform", sa.String(40), nullable=False),
        sa.Column("account_key", sa.String(80), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("credentials_ref", sa.String(240), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "platform", "account_key", name="uq_os_marketplace_account_identity"),
    )
    for name in ("tenant_id", "platform", "account_key", "status"):
        op.create_index(f"ix_os_marketplace_accounts_{name}", "os_marketplace_accounts", [name])
    op.create_index(
        "ix_os_marketplace_account_status",
        "os_marketplace_accounts",
        ["tenant_id", "platform", "status"],
    )

    op.create_table(
        "os_supplier_accounts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("os_suppliers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_key", sa.String(80), nullable=False),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("credentials_ref", sa.String(240), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "supplier_id", "account_key", name="uq_os_supplier_account_identity"),
    )
    for name in ("tenant_id", "supplier_id", "account_key", "status"):
        op.create_index(f"ix_os_supplier_accounts_{name}", "os_supplier_accounts", [name])
    op.create_index(
        "ix_os_supplier_account_status",
        "os_supplier_accounts",
        ["tenant_id", "supplier_id", "status"],
    )

    op.create_table(
        "os_outbox_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("event_key", sa.String(180), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("aggregate_type", sa.String(80), nullable=False),
        sa.Column("aggregate_id", sa.String(160), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("event_key", name="uq_os_outbox_events_event_key"),
    )
    for name in ("tenant_id", "event_key", "event_type", "aggregate_type", "aggregate_id", "status", "available_at", "next_attempt_at", "created_at"):
        op.create_index(f"ix_os_outbox_events_{name}", "os_outbox_events", [name])
    op.create_index("ix_os_outbox_dispatch", "os_outbox_events", ["status", "available_at", "next_attempt_at", "id"])
    op.create_index("ix_os_outbox_aggregate", "os_outbox_events", ["tenant_id", "aggregate_type", "aggregate_id", "id"])

    op.create_table(
        "os_state_transition_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", sa.String(160), nullable=False),
        sa.Column("from_state", sa.String(60), nullable=False),
        sa.Column("to_state", sa.String(60), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("metadata_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for name in ("tenant_id", "entity_type", "entity_id", "from_state", "to_state", "actor", "created_at"):
        op.create_index(f"ix_os_state_transition_events_{name}", "os_state_transition_events", [name])
    op.create_index(
        "ix_os_state_transition_entity",
        "os_state_transition_events",
        ["tenant_id", "entity_type", "entity_id", "created_at"],
    )

    op.create_table(
        "os_feature_flags",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("key", sa.String(120), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("value_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "key", name="uq_os_feature_flags_tenant_key"),
    )
    for name in ("tenant_id", "key", "enabled"):
        op.create_index(f"ix_os_feature_flags_{name}", "os_feature_flags", [name])

    for table_name in (
        "os_products",
        "os_listings",
        "os_sales_orders",
        "os_approval_requests",
        "os_operation_executions",
        "os_settlement_lines",
        "os_learning_signals",
        "os_background_tasks",
        "os_sync_cursors",
        "os_audit_events",
    ):
        _add_tenant_column(table_name)

    with op.batch_alter_table("os_listings") as batch:
        batch.add_column(sa.Column("marketplace_account_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_listings_marketplace_account_id",
            "os_marketplace_accounts",
            ["marketplace_account_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_listings_marketplace_account_id", ["marketplace_account_id"])

    with op.batch_alter_table("os_sales_orders") as batch:
        batch.add_column(sa.Column("marketplace_account_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_sales_orders_marketplace_account_id",
            "os_marketplace_accounts",
            ["marketplace_account_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_sales_orders_marketplace_account_id", ["marketplace_account_id"])

    with op.batch_alter_table("os_supplier_offers") as batch:
        batch.add_column(sa.Column("supplier_account_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_supplier_offers_supplier_account_id",
            "os_supplier_accounts",
            ["supplier_account_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_supplier_offers_supplier_account_id", ["supplier_account_id"])

    with op.batch_alter_table("os_fulfillments") as batch:
        batch.add_column(sa.Column("supplier_account_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_fulfillments_supplier_account_id",
            "os_supplier_accounts",
            ["supplier_account_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_fulfillments_supplier_account_id", ["supplier_account_id"])


def downgrade() -> None:
    with op.batch_alter_table("os_fulfillments") as batch:
        batch.drop_index("ix_os_fulfillments_supplier_account_id")
        batch.drop_constraint("fk_os_fulfillments_supplier_account_id", type_="foreignkey")
        batch.drop_column("supplier_account_id")

    with op.batch_alter_table("os_supplier_offers") as batch:
        batch.drop_index("ix_os_supplier_offers_supplier_account_id")
        batch.drop_constraint("fk_os_supplier_offers_supplier_account_id", type_="foreignkey")
        batch.drop_column("supplier_account_id")

    with op.batch_alter_table("os_sales_orders") as batch:
        batch.drop_index("ix_os_sales_orders_marketplace_account_id")
        batch.drop_constraint("fk_os_sales_orders_marketplace_account_id", type_="foreignkey")
        batch.drop_column("marketplace_account_id")

    with op.batch_alter_table("os_listings") as batch:
        batch.drop_index("ix_os_listings_marketplace_account_id")
        batch.drop_constraint("fk_os_listings_marketplace_account_id", type_="foreignkey")
        batch.drop_column("marketplace_account_id")

    for table_name in reversed((
        "os_products",
        "os_listings",
        "os_sales_orders",
        "os_approval_requests",
        "os_operation_executions",
        "os_settlement_lines",
        "os_learning_signals",
        "os_background_tasks",
        "os_sync_cursors",
        "os_audit_events",
    )):
        _drop_tenant_column(table_name)

    op.drop_table("os_feature_flags")
    op.drop_table("os_state_transition_events")
    op.drop_table("os_outbox_events")
    op.drop_table("os_supplier_accounts")
    op.drop_table("os_marketplace_accounts")
    op.drop_table("os_users")
    op.drop_table("os_tenants")
