"""Scope canonical commerce identities to tenant boundaries

Revision ID: 20261214_0007
Revises: 20261214_0006
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op


revision: str = "20261214_0007"
down_revision: Union[str, None] = "20261214_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("os_products") as batch:
        batch.drop_constraint("uq_os_products_sku", type_="unique")
        batch.create_unique_constraint(
            "uq_os_products_tenant_sku",
            ["tenant_id", "sku"],
        )

    with op.batch_alter_table("os_product_variants") as batch:
        batch.drop_constraint("uq_os_product_variants_sku", type_="unique")
        batch.create_unique_constraint(
            "uq_os_variant_product_sku",
            ["product_id", "sku"],
        )

    with op.batch_alter_table("os_listings") as batch:
        batch.drop_constraint("uq_os_listing_external", type_="unique")
        batch.create_unique_constraint(
            "uq_os_listing_external_tenant",
            ["tenant_id", "platform", "account_key", "external_product_id"],
        )

    with op.batch_alter_table("os_sales_orders") as batch:
        batch.drop_constraint("uq_os_sales_order_external", type_="unique")
        batch.create_unique_constraint(
            "uq_os_sales_order_external_tenant",
            ["tenant_id", "platform", "account_key", "external_order_id"],
        )


def downgrade() -> None:
    # Downgrade may fail if multiple tenants already use identical identities.
    # This is intentional: collapsing tenant-scoped identities back to global
    # uniqueness would otherwise silently destroy valid SaaS data.
    with op.batch_alter_table("os_sales_orders") as batch:
        batch.drop_constraint("uq_os_sales_order_external_tenant", type_="unique")
        batch.create_unique_constraint(
            "uq_os_sales_order_external",
            ["platform", "account_key", "external_order_id"],
        )

    with op.batch_alter_table("os_listings") as batch:
        batch.drop_constraint("uq_os_listing_external_tenant", type_="unique")
        batch.create_unique_constraint(
            "uq_os_listing_external",
            ["platform", "account_key", "external_product_id"],
        )

    with op.batch_alter_table("os_product_variants") as batch:
        batch.drop_constraint("uq_os_variant_product_sku", type_="unique")
        batch.create_unique_constraint("uq_os_product_variants_sku", ["sku"])

    with op.batch_alter_table("os_products") as batch:
        batch.drop_constraint("uq_os_products_tenant_sku", type_="unique")
        batch.create_unique_constraint("uq_os_products_sku", ["sku"])
