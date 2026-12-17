"""MercantOS UTC TIMESTAMPTZ backbone

Revision ID: 20261217_0016
Revises: 20261217_0015
Create Date: 2026-12-17

Canonical commerce timestamps are upgraded to PostgreSQL TIMESTAMPTZ while
legacy naive values are interpreted as UTC. SQLite keeps its native datetime
representation for local tests.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0016"
down_revision: Union[str, None] = "20261217_0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


BACKBONE_TIMESTAMPS: dict[str, tuple[str, ...]] = {
    "os_suppliers": ("last_checked_at", "created_at", "updated_at"),
    "os_products": ("created_at", "updated_at"),
    "os_product_variants": ("created_at", "updated_at"),
    "os_supplier_offers": ("last_synced_at", "created_at", "updated_at"),
    "os_offer_verifications": ("verified_at", "created_at", "updated_at"),
    "os_listings": ("last_synced_at", "created_at", "updated_at"),
    "os_listing_variants": ("last_synced_at", "updated_at"),
    "os_sales_orders": ("ordered_at", "created_at", "updated_at"),
    "os_sales_order_items": ("created_at", "updated_at"),
    "os_approval_requests": ("requested_at", "decided_at", "expires_at", "created_at"),
    "os_fulfillments": (
        "ordered_at", "shipped_at", "completed_at", "delivered_at", "created_at", "updated_at"
    ),
    "os_settlement_lines": (
        "finalized_at", "settled_at", "created_at", "updated_at"
    ),
    "os_learning_signals": ("observed_at", "created_at"),
    "os_outbox_events": (
        "available_at", "next_attempt_at", "processed_at", "published_at", "created_at", "updated_at"
    ),
}


def _columns(table_name: str) -> dict[str, dict]:
    return {row["name"]: row for row in sa.inspect(op.get_bind()).get_columns(table_name)}


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if column.name in _columns(table_name):
        return
    with op.batch_alter_table(table_name) as batch:
        batch.add_column(column)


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


def _upgrade_postgres_timestamp(table_name: str, column_name: str) -> None:
    row = _columns(table_name).get(column_name)
    if not row:
        return
    current_type = row["type"]
    if bool(getattr(current_type, "timezone", False)):
        return
    op.alter_column(
        table_name,
        column_name,
        existing_type=current_type,
        type_=sa.DateTime(timezone=True),
        existing_nullable=bool(row.get("nullable", True)),
        postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
    )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "os_offer_verifications" in tables:
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_offer_verifications "
            "SET created_at = COALESCE(verified_at, updated_at, CURRENT_TIMESTAMP) "
            "WHERE created_at IS NULL"
        ))
        _set_not_null("os_offer_verifications", "created_at")

    if "os_listing_variants" in tables:
        _add_column_if_missing(
            "os_listing_variants",
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_listing_variants "
            "SET updated_at = COALESCE(last_synced_at, CURRENT_TIMESTAMP) "
            "WHERE updated_at IS NULL"
        ))
        _set_not_null("os_listing_variants", "updated_at")

    if "os_approval_requests" in tables:
        _add_column_if_missing(
            "os_approval_requests",
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_approval_requests "
            "SET created_at = COALESCE(requested_at, CURRENT_TIMESTAMP) "
            "WHERE created_at IS NULL"
        ))
        _set_not_null("os_approval_requests", "created_at")

    if "os_fulfillments" in tables:
        _add_column_if_missing(
            "os_fulfillments",
            sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_fulfillments SET delivered_at = completed_at "
            "WHERE delivered_at IS NULL AND status = 'completed'"
        ))

    if "os_outbox_events" in tables:
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_outbox_events SET published_at = processed_at "
            "WHERE published_at IS NULL AND status = 'succeeded'"
        ))

    if bind.dialect.name == "postgresql":
        bind.execute(sa.text("SET TIME ZONE 'UTC'"))
        tables = set(sa.inspect(bind).get_table_names())
        for table_name, column_names in BACKBONE_TIMESTAMPS.items():
            if table_name not in tables:
                continue
            for column_name in column_names:
                _upgrade_postgres_timestamp(table_name, column_name)


def downgrade() -> None:
    # Contract-safe rollback keeps TIMESTAMPTZ and canonical evidence columns.
    # Older application versions remain compatible with the superset schema.
    pass
