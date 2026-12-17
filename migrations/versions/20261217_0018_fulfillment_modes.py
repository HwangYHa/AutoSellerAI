"""Add canonical fulfillment modes and internal fulfillment truth

Revision ID: 20261217_0018_fulfillment_modes
Revises: 20261217_0017_timestamptz_utc
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0018_fulfillment_modes"
down_revision: Union[str, None] = "20261217_0017_timestamptz_utc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_MODES = "('dropship','stocked','made_to_order','oem','manual')"


def upgrade() -> None:
    bind = op.get_bind()

    with op.batch_alter_table("os_products") as batch:
        batch.add_column(sa.Column(
            "fulfillment_mode", sa.String(length=30),
            nullable=False, server_default="dropship",
        ))
        batch.create_index("ix_os_products_fulfillment_mode", ["fulfillment_mode"])
        batch.create_check_constraint(
            "ck_os_product_fulfillment_mode",
            f"fulfillment_mode IN {_MODES}",
        )

    op.execute(sa.text(
        """
        UPDATE os_products
        SET fulfillment_mode = CASE
            WHEN lower(coalesce(product_type, '')) = 'stocked' THEN 'stocked'
            ELSE 'dropship'
        END
        """
    ))

    with op.batch_alter_table("os_product_variants") as batch:
        batch.add_column(sa.Column("fulfillment_unit_cost_krw", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("fulfillment_shipping_cost_krw", sa.BigInteger(), nullable=True))
        batch.add_column(sa.Column("fulfillment_stock_qty", sa.Integer(), nullable=True))
        batch.add_column(sa.Column(
            "fulfillment_reserved_qty", sa.Integer(),
            nullable=False, server_default="0",
        ))
        batch.add_column(sa.Column(
            "fulfillment_unit_cost_known", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.add_column(sa.Column(
            "fulfillment_shipping_cost_known", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.add_column(sa.Column(
            "fulfillment_stock_known", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.add_column(sa.Column(
            "fulfillment_lead_time_days", sa.Integer(),
            nullable=False, server_default="0",
        ))
        batch.create_index(
            "ix_os_product_variants_fulfillment_unit_cost_known",
            ["fulfillment_unit_cost_known"],
        )
        batch.create_index(
            "ix_os_product_variants_fulfillment_shipping_cost_known",
            ["fulfillment_shipping_cost_known"],
        )
        batch.create_index(
            "ix_os_product_variants_fulfillment_stock_known",
            ["fulfillment_stock_known"],
        )
        batch.create_check_constraint(
            "ck_os_variant_fulfillment_unit_cost_nonnegative",
            "fulfillment_unit_cost_krw IS NULL OR fulfillment_unit_cost_krw >= 0",
        )
        batch.create_check_constraint(
            "ck_os_variant_fulfillment_shipping_nonnegative",
            "fulfillment_shipping_cost_krw IS NULL OR fulfillment_shipping_cost_krw >= 0",
        )
        batch.create_check_constraint(
            "ck_os_variant_fulfillment_stock_nonnegative",
            "fulfillment_stock_qty IS NULL OR fulfillment_stock_qty >= 0",
        )
        batch.create_check_constraint(
            "ck_os_variant_fulfillment_reserved_nonnegative",
            "fulfillment_reserved_qty >= 0",
        )
        batch.create_check_constraint(
            "ck_os_variant_fulfillment_lead_nonnegative",
            "fulfillment_lead_time_days >= 0",
        )

    with op.batch_alter_table("os_sales_order_items") as batch:
        batch.add_column(sa.Column(
            "fulfillment_mode", sa.String(length=30),
            nullable=False, server_default="dropship",
        ))
        batch.create_index(
            "ix_os_sales_order_items_fulfillment_mode",
            ["fulfillment_mode"],
        )
        batch.create_check_constraint(
            "ck_os_order_item_fulfillment_mode",
            f"fulfillment_mode IN {_MODES}",
        )

    op.execute(sa.text(
        """
        UPDATE os_sales_order_items
        SET fulfillment_mode = COALESCE(
            (SELECT p.fulfillment_mode
             FROM os_products p
             WHERE p.id = os_sales_order_items.product_id),
            'dropship'
        )
        """
    ))

    with op.batch_alter_table("os_fulfillments") as batch:
        batch.add_column(sa.Column(
            "fulfillment_mode", sa.String(length=30),
            nullable=False, server_default="dropship",
        ))
        batch.add_column(sa.Column(
            "supply_cost_known", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.add_column(sa.Column(
            "shipping_cost_known", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.add_column(sa.Column(
            "inventory_reserved_qty", sa.Integer(),
            nullable=False, server_default="0",
        ))
        batch.add_column(sa.Column(
            "inventory_committed", sa.Boolean(),
            nullable=False, server_default=sa.false(),
        ))
        batch.create_index("ix_os_fulfillments_fulfillment_mode", ["fulfillment_mode"])
        batch.create_index("ix_os_fulfillments_supply_cost_known", ["supply_cost_known"])
        batch.create_index("ix_os_fulfillments_shipping_cost_known", ["shipping_cost_known"])
        batch.create_index("ix_os_fulfillments_inventory_committed", ["inventory_committed"])

    op.execute(sa.text(
        """
        UPDATE os_fulfillments
        SET fulfillment_mode = COALESCE(
            (SELECT i.fulfillment_mode
             FROM os_sales_order_items i
             WHERE i.id = os_fulfillments.order_item_id),
            'dropship'
        )
        """
    ))

    # Preserve known commercial evidence for historical dropship fulfillments.
    op.execute(sa.text(
        """
        UPDATE os_fulfillments
        SET supply_cost_known = TRUE
        WHERE supplier_offer_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM os_offer_verifications v
              WHERE v.offer_id = os_fulfillments.supplier_offer_id
                AND v.price_known = TRUE
          )
        """
    ))
    op.execute(sa.text(
        """
        UPDATE os_fulfillments
        SET shipping_cost_known = TRUE
        WHERE supplier_offer_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM os_offer_verifications v
              WHERE v.offer_id = os_fulfillments.supplier_offer_id
                AND v.shipping_fee_known = TRUE
          )
        """
    ))


def downgrade() -> None:
    with op.batch_alter_table("os_fulfillments") as batch:
        batch.drop_index("ix_os_fulfillments_inventory_committed")
        batch.drop_index("ix_os_fulfillments_shipping_cost_known")
        batch.drop_index("ix_os_fulfillments_supply_cost_known")
        batch.drop_index("ix_os_fulfillments_fulfillment_mode")
        batch.drop_column("inventory_committed")
        batch.drop_column("inventory_reserved_qty")
        batch.drop_column("shipping_cost_known")
        batch.drop_column("supply_cost_known")
        batch.drop_column("fulfillment_mode")

    with op.batch_alter_table("os_sales_order_items") as batch:
        batch.drop_constraint("ck_os_order_item_fulfillment_mode", type_="check")
        batch.drop_index("ix_os_sales_order_items_fulfillment_mode")
        batch.drop_column("fulfillment_mode")

    with op.batch_alter_table("os_product_variants") as batch:
        batch.drop_constraint("ck_os_variant_fulfillment_lead_nonnegative", type_="check")
        batch.drop_constraint("ck_os_variant_fulfillment_reserved_nonnegative", type_="check")
        batch.drop_constraint("ck_os_variant_fulfillment_stock_nonnegative", type_="check")
        batch.drop_constraint("ck_os_variant_fulfillment_shipping_nonnegative", type_="check")
        batch.drop_constraint("ck_os_variant_fulfillment_unit_cost_nonnegative", type_="check")
        batch.drop_index("ix_os_product_variants_fulfillment_stock_known")
        batch.drop_index("ix_os_product_variants_fulfillment_shipping_cost_known")
        batch.drop_index("ix_os_product_variants_fulfillment_unit_cost_known")
        batch.drop_column("fulfillment_lead_time_days")
        batch.drop_column("fulfillment_stock_known")
        batch.drop_column("fulfillment_shipping_cost_known")
        batch.drop_column("fulfillment_unit_cost_known")
        batch.drop_column("fulfillment_reserved_qty")
        batch.drop_column("fulfillment_stock_qty")
        batch.drop_column("fulfillment_shipping_cost_krw")
        batch.drop_column("fulfillment_unit_cost_krw")

    with op.batch_alter_table("os_products") as batch:
        batch.drop_constraint("ck_os_product_fulfillment_mode", type_="check")
        batch.drop_index("ix_os_products_fulfillment_mode")
        batch.drop_column("fulfillment_mode")
