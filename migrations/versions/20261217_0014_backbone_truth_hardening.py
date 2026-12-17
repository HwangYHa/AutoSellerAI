"""MercantOS backbone truth hardening

Revision ID: 20261217_0014
Revises: 20261215_0013
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0014"
down_revision: Union[str, None] = "20261215_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Supplier facts: unknown != zero. Backfill truth flags before enforcing checks.
    with op.batch_alter_table("os_offer_verifications") as batch:
        batch.add_column(
            sa.Column(
                "verification_status",
                sa.String(30),
                nullable=False,
                server_default="unverified",
            )
        )
        batch.create_index(
            "ix_os_offer_verifications_verification_status",
            ["verification_status"],
        )

    # Expand first: legacy 0013 columns are NOT NULL, so PostgreSQL must
    # permit NULL before backfilling unknown facts. This ordering is critical for
    # real upgraded databases that already contain unverified supplier offers.
    with op.batch_alter_table("os_supplier_offers") as batch:
        batch.alter_column(
            "supply_price_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            nullable=True,
        )
        batch.alter_column(
            "shipping_fee_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            nullable=True,
        )
        batch.alter_column(
            "moq",
            existing_type=sa.Integer(),
            nullable=True,
        )

    # Invalid legacy values are demoted back to unknown before NULL normalization.
    op.execute(
        """
        UPDATE os_offer_verifications
        SET price_known = FALSE
        WHERE offer_id IN (
            SELECT id FROM os_supplier_offers
            WHERE supply_price_krw IS NULL OR supply_price_krw <= 0
        )
        """
    )
    op.execute(
        """
        UPDATE os_offer_verifications
        SET stock_known = FALSE
        WHERE offer_id IN (
            SELECT id FROM os_supplier_offers
            WHERE stock_qty IS NULL OR stock_qty < 0
        )
        """
    )
    op.execute(
        """
        UPDATE os_offer_verifications
        SET moq_known = FALSE
        WHERE offer_id IN (
            SELECT id FROM os_supplier_offers
            WHERE moq IS NULL OR moq < 1
        )
        """
    )
    op.execute(
        """
        UPDATE os_offer_verifications
        SET verification_status = CASE
            WHEN price_known IS TRUE
             AND shipping_fee_known IS TRUE
             AND stock_known IS TRUE
             AND moq_known IS TRUE
             AND variant_identity_verified IS TRUE
             AND online_sale_allowed IS TRUE
             AND authenticity_evidence_available IS TRUE
                THEN 'verified'
            WHEN price_known IS TRUE
              OR shipping_fee_known IS TRUE
              OR stock_known IS TRUE
              OR moq_known IS TRUE
              OR variant_identity_verified IS TRUE
                THEN 'needs_review'
            ELSE 'unverified'
        END
        """
    )

    op.execute(
        """
        UPDATE os_supplier_offers
        SET supply_price_krw = NULL
        WHERE NOT EXISTS (
            SELECT 1 FROM os_offer_verifications v
            WHERE v.offer_id = os_supplier_offers.id
              AND v.price_known IS TRUE
        )
        """
    )
    op.execute(
        """
        UPDATE os_supplier_offers
        SET shipping_fee_krw = NULL
        WHERE NOT EXISTS (
            SELECT 1 FROM os_offer_verifications v
            WHERE v.offer_id = os_supplier_offers.id
              AND v.shipping_fee_known IS TRUE
        )
        """
    )
    op.execute(
        """
        UPDATE os_supplier_offers
        SET stock_qty = NULL
        WHERE NOT EXISTS (
            SELECT 1 FROM os_offer_verifications v
            WHERE v.offer_id = os_supplier_offers.id
              AND v.stock_known IS TRUE
        )
        """
    )
    op.execute(
        """
        UPDATE os_supplier_offers
        SET moq = NULL
        WHERE NOT EXISTS (
            SELECT 1 FROM os_offer_verifications v
            WHERE v.offer_id = os_supplier_offers.id
              AND v.moq_known IS TRUE
        )
        """
    )

    with op.batch_alter_table("os_supplier_offers") as batch:
        batch.create_check_constraint(
            "ck_os_supplier_offer_supply_price_positive",
            "supply_price_krw IS NULL OR supply_price_krw > 0",
        )
        batch.create_check_constraint(
            "ck_os_supplier_offer_shipping_fee_nonnegative",
            "shipping_fee_krw IS NULL OR shipping_fee_krw >= 0",
        )
        batch.create_check_constraint(
            "ck_os_supplier_offer_stock_nonnegative",
            "stock_qty IS NULL OR stock_qty >= 0",
        )
        batch.create_check_constraint(
            "ck_os_supplier_offer_moq_positive",
            "moq IS NULL OR moq >= 1",
        )

    # Explicit option/offer lineage.
    with op.batch_alter_table("os_listing_variants") as batch:
        batch.add_column(sa.Column("active_supplier_offer_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_listing_variant_active_supplier_offer",
            "os_supplier_offers",
            ["active_supplier_offer_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(
            "ix_os_listing_variants_active_supplier_offer_id",
            ["active_supplier_offer_id"],
        )
        batch.alter_column(
            "sale_price_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )

    with op.batch_alter_table("os_listings") as batch:
        batch.alter_column(
            "sale_price_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )

    with op.batch_alter_table("os_sales_order_items") as batch:
        batch.add_column(sa.Column("listing_variant_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("line_gross_krw", sa.BigInteger(), nullable=True))
        batch.create_foreign_key(
            "fk_os_order_item_listing_variant",
            "os_listing_variants",
            ["listing_variant_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index(
            "ix_os_sales_order_items_listing_variant_id",
            ["listing_variant_id"],
        )
        batch.alter_column(
            "unit_sale_price_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch.create_check_constraint(
            "ck_os_order_item_quantity_positive",
            "quantity > 0",
        )
        batch.create_check_constraint(
            "ck_os_order_item_unit_price_nonnegative",
            "unit_sale_price_krw >= 0",
        )
        batch.create_check_constraint(
            "ck_os_order_item_line_gross_nonnegative",
            "line_gross_krw IS NULL OR line_gross_krw >= 0",
        )

    op.execute(
        """
        UPDATE os_sales_order_items
        SET line_gross_krw = unit_sale_price_krw * quantity
        WHERE line_gross_krw IS NULL
        """
    )

    with op.batch_alter_table("os_fulfillments") as batch:
        batch.add_column(sa.Column("approval_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_os_fulfillment_approval",
            "os_approval_requests",
            ["approval_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_fulfillments_approval_id", ["approval_id"])
        batch.alter_column(
            "supply_cost_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )
        batch.alter_column(
            "shipping_cost_krw",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )

    # SettlementLine becomes an explicit mutable summary with truth/finalization state.
    with op.batch_alter_table("os_settlement_lines") as batch:
        batch.add_column(sa.Column("fulfillment_id", sa.Integer(), nullable=True))
        batch.add_column(
            sa.Column("other_cost_krw", sa.BigInteger(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column(
                "settlement_stage",
                sa.String(20),
                nullable=False,
                server_default="estimated",
            )
        )
        batch.add_column(
            sa.Column(
                "ad_cost_attribution_status",
                sa.String(20),
                nullable=False,
                server_default="unattributed",
            )
        )
        batch.add_column(
            sa.Column(
                "is_finalized",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(sa.Column("finalized_at", sa.DateTime(), nullable=True))
        batch.create_foreign_key(
            "fk_os_settlement_fulfillment",
            "os_fulfillments",
            ["fulfillment_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_settlement_lines_fulfillment_id", ["fulfillment_id"])
        batch.create_index("ix_os_settlement_lines_settlement_stage", ["settlement_stage"])
        batch.create_index(
            "ix_os_settlement_lines_ad_cost_attribution_status",
            ["ad_cost_attribution_status"],
        )
        batch.create_index("ix_os_settlement_lines_is_finalized", ["is_finalized"])
        batch.create_index("ix_os_settlement_lines_finalized_at", ["finalized_at"])
        for column in (
            "gross_revenue_krw",
            "supply_cost_krw",
            "platform_fee_krw",
            "shipping_cost_krw",
            "ad_cost_krw",
            "return_cost_krw",
            "tax_cost_krw",
            "net_profit_krw",
        ):
            batch.alter_column(
                column,
                existing_type=sa.Integer(),
                type_=sa.BigInteger(),
                existing_nullable=False,
            )
        batch.create_check_constraint(
            "ck_os_settlement_stage",
            "settlement_stage IN ('estimated', 'confirmed')",
        )
        batch.create_check_constraint(
            "ck_os_settlement_ad_attribution",
            "ad_cost_attribution_status IN ('not_run', 'unattributed', 'attributed')",
        )
        batch.create_check_constraint(
            "ck_os_settlement_finalized_consistency",
            "(is_finalized = FALSE) OR "
            "(settlement_stage = 'confirmed' AND finalized_at IS NOT NULL)",
        )

    op.execute(
        """
        UPDATE os_settlement_lines
        SET ad_cost_attribution_status = CASE
            WHEN ad_cost_krw > 0 THEN 'attributed'
            ELSE 'unattributed'
        END,
        settlement_stage = 'estimated',
        is_finalized = FALSE,
        finalized_at = NULL
        """
    )
    op.execute(
        """
        UPDATE os_settlement_lines AS s
        SET fulfillment_id = (
            SELECT f.id
            FROM os_fulfillments f
            WHERE f.order_item_id = s.order_item_id
            LIMIT 1
        )
        WHERE fulfillment_id IS NULL
        """
    )

    # These automation tables are create_all-managed in some historical
    # installations and absent in a fresh Alembic-only database. Widen them only
    # when they already exist; the current ORM creates fresh copies as BIGINT.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "os_channel_settlements" in tables:
        with op.batch_alter_table("os_channel_settlements") as batch:
            for column in (
                "gross_revenue_krw",
                "platform_fee_krw",
                "shipping_amount_krw",
                "settlement_amount_krw",
            ):
                batch.alter_column(
                    column,
                    existing_type=sa.Integer(),
                    type_=sa.BigInteger(),
                    existing_nullable=False,
                )

    if "os_payment_sessions" in tables:
        with op.batch_alter_table("os_payment_sessions") as batch:
            for column in ("expected_amount_krw", "actual_amount_krw"):
                batch.alter_column(
                    column,
                    existing_type=sa.Integer(),
                    type_=sa.BigInteger(),
                    existing_nullable=False,
                )


def downgrade() -> None:
    # Downgrade intentionally preserves data where possible but cannot recover
    # the semantic distinction between legacy zero and unknown NULL.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "os_payment_sessions" in tables:
        with op.batch_alter_table("os_payment_sessions") as batch:
            for column in ("expected_amount_krw", "actual_amount_krw"):
                batch.alter_column(column, existing_type=sa.BigInteger(), type_=sa.Integer())

    if "os_channel_settlements" in tables:
        with op.batch_alter_table("os_channel_settlements") as batch:
            for column in (
                "gross_revenue_krw",
                "platform_fee_krw",
                "shipping_amount_krw",
                "settlement_amount_krw",
            ):
                batch.alter_column(column, existing_type=sa.BigInteger(), type_=sa.Integer())

    with op.batch_alter_table("os_settlement_lines") as batch:
        batch.drop_constraint("ck_os_settlement_finalized_consistency", type_="check")
        batch.drop_constraint("ck_os_settlement_ad_attribution", type_="check")
        batch.drop_constraint("ck_os_settlement_stage", type_="check")
        batch.drop_index("ix_os_settlement_lines_finalized_at")
        batch.drop_index("ix_os_settlement_lines_is_finalized")
        batch.drop_index("ix_os_settlement_lines_ad_cost_attribution_status")
        batch.drop_index("ix_os_settlement_lines_settlement_stage")
        batch.drop_index("ix_os_settlement_lines_fulfillment_id")
        batch.drop_constraint("fk_os_settlement_fulfillment", type_="foreignkey")
        batch.drop_column("finalized_at")
        batch.drop_column("is_finalized")
        batch.drop_column("ad_cost_attribution_status")
        batch.drop_column("settlement_stage")
        batch.drop_column("other_cost_krw")
        batch.drop_column("fulfillment_id")
        for column in (
            "gross_revenue_krw",
            "supply_cost_krw",
            "platform_fee_krw",
            "shipping_cost_krw",
            "ad_cost_krw",
            "return_cost_krw",
            "tax_cost_krw",
            "net_profit_krw",
        ):
            batch.alter_column(column, existing_type=sa.BigInteger(), type_=sa.Integer())

    with op.batch_alter_table("os_fulfillments") as batch:
        batch.drop_index("ix_os_fulfillments_approval_id")
        batch.drop_constraint("fk_os_fulfillment_approval", type_="foreignkey")
        batch.drop_column("approval_id")
        batch.alter_column("supply_cost_krw", existing_type=sa.BigInteger(), type_=sa.Integer())
        batch.alter_column("shipping_cost_krw", existing_type=sa.BigInteger(), type_=sa.Integer())

    with op.batch_alter_table("os_sales_order_items") as batch:
        batch.drop_constraint("ck_os_order_item_line_gross_nonnegative", type_="check")
        batch.drop_constraint("ck_os_order_item_unit_price_nonnegative", type_="check")
        batch.drop_constraint("ck_os_order_item_quantity_positive", type_="check")
        batch.drop_index("ix_os_sales_order_items_listing_variant_id")
        batch.drop_constraint("fk_os_order_item_listing_variant", type_="foreignkey")
        batch.drop_column("line_gross_krw")
        batch.drop_column("listing_variant_id")
        batch.alter_column("unit_sale_price_krw", existing_type=sa.BigInteger(), type_=sa.Integer())

    with op.batch_alter_table("os_listings") as batch:
        batch.alter_column("sale_price_krw", existing_type=sa.BigInteger(), type_=sa.Integer())

    with op.batch_alter_table("os_listing_variants") as batch:
        batch.drop_index("ix_os_listing_variants_active_supplier_offer_id")
        batch.drop_constraint("fk_os_listing_variant_active_supplier_offer", type_="foreignkey")
        batch.drop_column("active_supplier_offer_id")
        batch.alter_column("sale_price_krw", existing_type=sa.BigInteger(), type_=sa.Integer())

    op.execute("UPDATE os_supplier_offers SET supply_price_krw = 0 WHERE supply_price_krw IS NULL")
    op.execute("UPDATE os_supplier_offers SET shipping_fee_krw = 0 WHERE shipping_fee_krw IS NULL")
    op.execute("UPDATE os_supplier_offers SET moq = 1 WHERE moq IS NULL")
    with op.batch_alter_table("os_supplier_offers") as batch:
        batch.drop_constraint("ck_os_supplier_offer_moq_positive", type_="check")
        batch.drop_constraint("ck_os_supplier_offer_stock_nonnegative", type_="check")
        batch.drop_constraint("ck_os_supplier_offer_shipping_fee_nonnegative", type_="check")
        batch.drop_constraint("ck_os_supplier_offer_supply_price_positive", type_="check")
        batch.alter_column("moq", existing_type=sa.Integer(), nullable=False)
        batch.alter_column("shipping_fee_krw", existing_type=sa.BigInteger(), type_=sa.Integer(), nullable=False)
        batch.alter_column("supply_price_krw", existing_type=sa.BigInteger(), type_=sa.Integer(), nullable=False)

    with op.batch_alter_table("os_offer_verifications") as batch:
        batch.drop_index("ix_os_offer_verifications_verification_status")
        batch.drop_column("verification_status")
