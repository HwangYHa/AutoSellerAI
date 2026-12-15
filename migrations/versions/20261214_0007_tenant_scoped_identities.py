"""Scope canonical commerce identities to tenant boundaries

Revision ID: 20261214_0007
Revises: 20261214_0006
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_0007"
down_revision: Union[str, None] = "20261214_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _unique_layout(table_name: str) -> tuple[list[tuple[str | None, tuple[str, ...]]], list[tuple[str | None, tuple[str, ...]]]]:
    """Return unique constraints/indexes using their actual database names.

    Historical SQLite -> PostgreSQL reflection can turn an unnamed SQLite UNIQUE
    declaration into a PostgreSQL-generated constraint name such as
    os_products_sku_key. Migrations must therefore identify legacy uniqueness
    by its columns rather than assuming the Alembic-era name exists.
    """
    inspector = sa.inspect(op.get_bind())
    constraints = [
        (row.get("name"), tuple(row.get("column_names") or ()))
        for row in inspector.get_unique_constraints(table_name)
    ]
    indexes = [
        (row.get("name"), tuple(row.get("column_names") or ()))
        for row in inspector.get_indexes(table_name)
        if row.get("unique") and not row.get("duplicates_constraint")
    ]
    return constraints, indexes


def _replace_unique(
    table_name: str,
    *,
    old_columns: Sequence[str],
    new_name: str,
    new_columns: Sequence[str],
) -> None:
    old_columns_tuple = tuple(old_columns)
    new_columns_tuple = tuple(new_columns)
    constraints, indexes = _unique_layout(table_name)

    target_exists = any(columns == new_columns_tuple for _, columns in constraints)
    target_exists = target_exists or any(columns == new_columns_tuple for _, columns in indexes)

    legacy_constraints = [
        name for name, columns in constraints
        if name and columns == old_columns_tuple
    ]
    legacy_indexes = [
        name for name, columns in indexes
        if name and columns == old_columns_tuple
    ]

    if not legacy_constraints and not legacy_indexes and target_exists:
        return

    with op.batch_alter_table(table_name) as batch:
        for name in legacy_constraints:
            batch.drop_constraint(name, type_="unique")
        for name in legacy_indexes:
            batch.drop_index(name)
        if not target_exists:
            batch.create_unique_constraint(new_name, list(new_columns_tuple))


def upgrade() -> None:
    _replace_unique(
        "os_products",
        old_columns=["sku"],
        new_name="uq_os_products_tenant_sku",
        new_columns=["tenant_id", "sku"],
    )
    _replace_unique(
        "os_product_variants",
        old_columns=["sku"],
        new_name="uq_os_variant_product_sku",
        new_columns=["product_id", "sku"],
    )
    _replace_unique(
        "os_listings",
        old_columns=["platform", "account_key", "external_product_id"],
        new_name="uq_os_listing_external_tenant",
        new_columns=["tenant_id", "platform", "account_key", "external_product_id"],
    )
    _replace_unique(
        "os_sales_orders",
        old_columns=["platform", "account_key", "external_order_id"],
        new_name="uq_os_sales_order_external_tenant",
        new_columns=["tenant_id", "platform", "account_key", "external_order_id"],
    )


def downgrade() -> None:
    # Downgrade may fail if multiple tenants already use identical identities.
    # This is intentional: collapsing tenant-scoped identities back to global
    # uniqueness would otherwise silently destroy valid data.
    _replace_unique(
        "os_sales_orders",
        old_columns=["tenant_id", "platform", "account_key", "external_order_id"],
        new_name="uq_os_sales_order_external",
        new_columns=["platform", "account_key", "external_order_id"],
    )
    _replace_unique(
        "os_listings",
        old_columns=["tenant_id", "platform", "account_key", "external_product_id"],
        new_name="uq_os_listing_external",
        new_columns=["platform", "account_key", "external_product_id"],
    )
    _replace_unique(
        "os_product_variants",
        old_columns=["product_id", "sku"],
        new_name="uq_os_product_variants_sku",
        new_columns=["sku"],
    )
    _replace_unique(
        "os_products",
        old_columns=["tenant_id", "sku"],
        new_name="uq_os_products_sku",
        new_columns=["sku"],
    )
