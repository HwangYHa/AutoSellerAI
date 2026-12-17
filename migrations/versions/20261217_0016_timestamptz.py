"""Promote canonical MercantOS timestamps to PostgreSQL TIMESTAMPTZ.

Revision ID: 20261217_0016
Revises: 20261217_0015
Create Date: 2026-12-17

Historical timestamp-without-time-zone values are already UTC by application
contract, so PostgreSQL converts them with AT TIME ZONE 'UTC'.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0016"
down_revision: Union[str, None] = "20261217_0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TIMESTAMP_COLUMNS: dict[str, tuple[str, ...]] = {
    "os_suppliers": ("last_checked_at", "created_at", "updated_at"),
    "os_products": ("created_at", "updated_at"),
    "os_product_variants": ("created_at", "updated_at"),
    "os_supplier_offers": ("last_synced_at", "created_at", "updated_at"),
    "os_offer_verifications": ("verified_at", "updated_at"),
    "os_listings": ("last_synced_at", "created_at", "updated_at"),
    "os_listing_variants": ("last_synced_at",),
    "os_sales_orders": ("ordered_at", "created_at", "updated_at"),
    "os_sales_order_items": ("created_at", "updated_at"),
    "os_approval_requests": ("requested_at", "decided_at", "expires_at"),
    "os_operation_executions": ("started_at", "finished_at", "created_at"),
    "os_fulfillments": ("ordered_at", "shipped_at", "completed_at", "created_at", "updated_at"),
    "os_settlement_lines": ("finalized_at", "settled_at", "created_at", "updated_at"),
    "os_learning_signals": ("observed_at",),
    "os_background_tasks": ("started_at", "finished_at", "created_at"),
    "os_sync_cursors": ("last_success_at", "updated_at"),
    "os_audit_events": ("created_at",),
    "os_tenants": ("created_at", "updated_at"),
    "os_users": ("last_login_at", "created_at", "password_changed_at", "updated_at"),
    "os_user_sessions": ("expires_at", "last_seen_at", "revoked_at", "created_at"),
    "os_marketplace_accounts": ("last_checked_at", "created_at", "updated_at"),
    "os_supplier_accounts": ("last_checked_at", "created_at", "updated_at"),
    "os_outbox_events": (
        "available_at",
        "next_attempt_at",
        "processed_at",
        "published_at",
        "created_at",
        "updated_at",
    ),
    "os_state_transition_events": ("created_at",),
    "os_feature_flags": ("updated_at",),
}


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    for table, names in TIMESTAMP_COLUMNS.items():
        if table not in tables:
            continue
        columns = {row["name"]: row for row in inspector.get_columns(table)}
        for name in names:
            row = columns.get(name)
            if row is None:
                continue
            existing_type = row["type"]
            if bool(getattr(existing_type, "timezone", False)):
                continue
            op.alter_column(
                table,
                name,
                existing_type=existing_type,
                type_=sa.DateTime(timezone=True),
                existing_nullable=bool(row.get("nullable", True)),
                postgresql_using=f"{name} AT TIME ZONE 'UTC'",
            )


def downgrade() -> None:
    # Keep TIMESTAMPTZ on application rollback. Converting back would discard
    # explicit timezone semantics and is therefore intentionally non-destructive.
    pass
