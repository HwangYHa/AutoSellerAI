"""MercantOS PostgreSQL 17 commerce backbone hardening.

Revision ID: 20261217_0014
Revises: 20261215_0013
Create Date: 2026-12-17

Expand-contract migration:
- preserves the existing canonical os_* tables and API contracts;
- promotes KRW ledger columns to BIGINT on PostgreSQL;
- represents unknown supplier facts with NULL + explicit *_known flags;
- adds item-level listing/fulfillment/settlement linkage;
- adds settlement finalization and ad attribution state;
- enriches Approval and Transactional Outbox metadata.

The migration is intentionally conservative: historical rows that cannot prove
advertising attribution are backfilled as "unattributed", therefore they remain
estimated until a service-layer confirmation gate revalidates them.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0014"
down_revision: Union[str, None] = "20261215_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> dict[str, dict]:
    return {c["name"]: c for c in sa.inspect(op.get_bind()).get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {str(x.get("name") or "") for x in sa.inspect(op.get_bind()).get_indexes(table)}


def _checks(table: str) -> set[str]:
    return {str(x.get("name") or "") for x in sa.inspect(op.get_bind()).get_check_constraints(table)}


def _add_column_if_missing(table: str, column: sa.Column) -> None:
    if table not in _tables() or column.name in _columns(table):
        return
    op.add_column(table, column)


def _create_index_if_missing(
    name: str,
    table: str,
    columns: list[str],
    *,
    unique: bool = False,
) -> None:
    if table not in _tables() or name in _indexes(table):
        return
    op.create_index(name, table, columns, unique=unique)


def _money_type() -> sa.TypeEngine:
    return sa.BigInteger()


def _alter_money_columns(table: str, names: tuple[str, ...], *, nullable: bool | None = None) -> None:
    if table not in _tables():
        return
    existing = _columns(table)
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite INTEGER already stores signed 64-bit values. Rebuilding large
        # tables solely for an affinity-equivalent type change is unnecessary.
        if nullable is not None:
            with op.batch_alter_table(table) as batch:
                for name in names:
                    if name in existing and bool(existing[name].get("nullable")) != nullable:
                        batch.alter_column(
                            name,
                            existing_type=existing[name]["type"],
                            existing_nullable=bool(existing[name].get("nullable")),
                            nullable=nullable,
                        )
        return

    with op.batch_alter_table(table) as batch:
        for name in names:
            if name not in existing:
                continue
            kwargs = {
                "existing_type": existing[name]["type"],
                "type_": _money_type(),
                "postgresql_using": f"{name}::bigint",
            }
            if nullable is not None:
                kwargs["existing_nullable"] = bool(existing[name].get("nullable"))
                kwargs["nullable"] = nullable
            batch.alter_column(name, **kwargs)


def upgrade() -> None:
    tables = _tables()

    # ------------------------------------------------------------------
    # Supplier-offer facts: NULL means unknown; 0 means verified zero.
    # ------------------------------------------------------------------
    if "os_supplier_offers" in tables:
        _alter_money_columns("os_supplier_offers", ("supply_price_krw", "shipping_fee_krw"), nullable=True)

        # Existing verification rows are authoritative for whether a numeric
        # value is known. Clear legacy zero/old values when the flag says false.
        if "os_offer_verifications" in tables:
            op.execute(sa.text("""
                UPDATE os_supplier_offers
                   SET supply_price_krw = NULL
                 WHERE EXISTS (
                     SELECT 1
                       FROM os_offer_verifications v
                      WHERE v.offer_id = os_supplier_offers.id
                        AND v.price_known = FALSE
                 )
            """))
            op.execute(sa.text("""
                UPDATE os_supplier_offers
                   SET shipping_fee_krw = NULL
                 WHERE EXISTS (
                     SELECT 1
                       FROM os_offer_verifications v
                      WHERE v.offer_id = os_supplier_offers.id
                        AND v.shipping_fee_known = FALSE
                 )
            """))
            op.execute(sa.text("""
                UPDATE os_supplier_offers
                   SET stock_qty = NULL
                 WHERE EXISTS (
                     SELECT 1
                       FROM os_offer_verifications v
                      WHERE v.offer_id = os_supplier_offers.id
                        AND v.stock_known = FALSE
                 )
            """))

    # ------------------------------------------------------------------
    # Offer verification state.
    # ------------------------------------------------------------------
    if "os_offer_verifications" in tables:
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("option_id_known", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("authenticity_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("verification_status", sa.String(30), nullable=False, server_default="unverified"),
        )
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("verified_by", sa.String(120), nullable=False, server_default=""),
        )
        _create_index_if_missing(
            "ix_os_offer_verifications_verification_status",
            "os_offer_verifications",
            ["verification_status"],
        )
        op.execute(sa.text("""
            UPDATE os_offer_verifications
               SET option_id_known = variant_identity_verified,
                   authenticity_verified = authenticity_evidence_available,
                   verification_status = CASE
                       WHEN price_known
                        AND shipping_fee_known
                        AND stock_known
                        AND moq_known
                        AND variant_identity_verified
                        AND online_sale_allowed
                        AND authenticity_evidence_available
                       THEN 'verified'
                       ELSE 'needs_review'
                   END
        """))

    # ------------------------------------------------------------------
    # Listing and order item linkage.
    # ------------------------------------------------------------------
    if "os_listing_variants" in tables:
        _add_column_if_missing(
            "os_listing_variants",
            sa.Column(
                "active_supplier_offer_id",
                sa.Integer(),
                sa.ForeignKey("os_supplier_offers.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        _add_column_if_missing(
            "os_listing_variants",
            sa.Column("sync_status", sa.String(30), nullable=False, server_default="unknown"),
        )
        _create_index_if_missing(
            "ix_os_listing_variants_active_supplier_offer_id",
            "os_listing_variants",
            ["active_supplier_offer_id"],
        )
        _create_index_if_missing(
            "ix_os_listing_variants_sync_status",
            "os_listing_variants",
            ["sync_status"],
        )
        _alter_money_columns("os_listing_variants", ("sale_price_krw",))

    if "os_listings" in tables:
        _alter_money_columns("os_listings", ("sale_price_krw",))

    if "os_sales_orders" in tables:
        _add_column_if_missing(
            "os_sales_orders",
            sa.Column("buyer_masked_ref", sa.String(160), nullable=False, server_default=""),
        )
        _add_column_if_missing(
            "os_sales_orders",
            sa.Column("raw_payload_hash", sa.String(64), nullable=False, server_default=""),
        )
        _create_index_if_missing("ix_os_sales_orders_buyer_masked_ref", "os_sales_orders", ["buyer_masked_ref"])
        _create_index_if_missing("ix_os_sales_orders_raw_payload_hash", "os_sales_orders", ["raw_payload_hash"])

    if "os_sales_order_items" in tables:
        _add_column_if_missing(
            "os_sales_order_items",
            sa.Column(
                "listing_variant_id",
                sa.Integer(),
                sa.ForeignKey("os_listing_variants.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        _add_column_if_missing(
            "os_sales_order_items",
            sa.Column("line_gross_krw", _money_type(), nullable=False, server_default="0"),
        )
        _create_index_if_missing(
            "ix_os_sales_order_items_listing_variant_id",
            "os_sales_order_items",
            ["listing_variant_id"],
        )
        _alter_money_columns("os_sales_order_items", ("unit_sale_price_krw", "line_gross_krw"))
        op.execute(sa.text("""
            UPDATE os_sales_order_items
               SET line_gross_krw = CAST(quantity AS BIGINT) * CAST(unit_sale_price_krw AS BIGINT)
             WHERE line_gross_krw = 0
               AND quantity > 0
               AND unit_sale_price_krw >= 0
        """))

    # ------------------------------------------------------------------
    # Approval gate and fulfillment execution metadata.
    # ------------------------------------------------------------------
    if "os_approval_requests" in tables:
        _add_column_if_missing(
            "os_approval_requests",
            sa.Column("planner_mode", sa.String(30), nullable=False, server_default="deterministic"),
        )
        _create_index_if_missing("ix_os_approval_requests_planner_mode", "os_approval_requests", ["planner_mode"])

    if "os_fulfillments" in tables:
        _add_column_if_missing(
            "os_fulfillments",
            sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("os_suppliers.id", ondelete="SET NULL"), nullable=True),
        )
        _add_column_if_missing(
            "os_fulfillments",
            sa.Column(
                "approval_id",
                sa.Integer(),
                sa.ForeignKey("os_approval_requests.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        _add_column_if_missing(
            "os_fulfillments",
            sa.Column("idempotency_key", sa.String(160), nullable=True),
        )
        _add_column_if_missing(
            "os_fulfillments",
            sa.Column("carrier_code", sa.String(80), nullable=False, server_default=""),
        )
        for name in ("supplier_id", "approval_id", "idempotency_key", "carrier_code"):
            _create_index_if_missing(f"ix_os_fulfillments_{name}", "os_fulfillments", [name])

        if "uq_os_fulfillments_idempotency_key" not in {
            str(x.get("name") or "")
            for x in sa.inspect(op.get_bind()).get_unique_constraints("os_fulfillments")
        }:
            with op.batch_alter_table("os_fulfillments") as batch:
                batch.create_unique_constraint(
                    "uq_os_fulfillments_idempotency_key",
                    ["idempotency_key"],
                )

        _alter_money_columns("os_fulfillments", ("supply_cost_krw", "shipping_cost_krw"), nullable=True)
        if "os_offer_verifications" in tables:
            op.execute(sa.text("""
                UPDATE os_fulfillments
                   SET supply_cost_krw = NULL
                 WHERE supplier_offer_id IS NOT NULL
                   AND EXISTS (
                       SELECT 1 FROM os_offer_verifications v
                        WHERE v.offer_id = os_fulfillments.supplier_offer_id
                          AND v.price_known = FALSE
                   )
            """))
            op.execute(sa.text("""
                UPDATE os_fulfillments
                   SET shipping_cost_krw = NULL
                 WHERE supplier_offer_id IS NOT NULL
                   AND EXISTS (
                       SELECT 1 FROM os_offer_verifications v
                        WHERE v.offer_id = os_fulfillments.supplier_offer_id
                          AND v.shipping_fee_known = FALSE
                   )
            """))

        # Backfill supplier_id through the offer relation.
        op.execute(sa.text("""
            UPDATE os_fulfillments
               SET supplier_id = (
                   SELECT o.supplier_id
                     FROM os_supplier_offers o
                    WHERE o.id = os_fulfillments.supplier_offer_id
               )
             WHERE supplier_id IS NULL
               AND supplier_offer_id IS NOT NULL
        """))

    # ------------------------------------------------------------------
    # Settlement ledger: estimated vs confirmed and ad attribution truth.
    # ------------------------------------------------------------------
    if "os_settlement_lines" in tables:
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column(
                "fulfillment_id",
                sa.Integer(),
                sa.ForeignKey("os_fulfillments.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("settlement_stage", sa.String(20), nullable=False, server_default="estimated"),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column(
                "ad_cost_attribution_status",
                sa.String(20),
                nullable=False,
                server_default="unattributed",
            ),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("other_cost_krw", _money_type(), nullable=True),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("is_finalized", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("finalized_at", sa.DateTime(), nullable=True),
        )

        for name in (
            "fulfillment_id",
            "settlement_stage",
            "ad_cost_attribution_status",
            "is_finalized",
            "finalized_at",
        ):
            _create_index_if_missing(f"ix_os_settlement_lines_{name}", "os_settlement_lines", [name])

        _alter_money_columns(
            "os_settlement_lines",
            ("gross_revenue_krw", "net_profit_krw"),
        )
        _alter_money_columns(
            "os_settlement_lines",
            (
                "supply_cost_krw",
                "platform_fee_krw",
                "shipping_cost_krw",
                "ad_cost_krw",
                "return_cost_krw",
                "tax_cost_krw",
                "other_cost_krw",
            ),
            nullable=True,
        )

        # Existing positive ad spend proves attribution. Zero does not prove that
        # no campaign ran, therefore historical zero remains "unattributed".
        op.execute(sa.text("""
            UPDATE os_settlement_lines
               SET ad_cost_attribution_status = CASE
                   WHEN ad_cost_krw IS NOT NULL AND ad_cost_krw > 0 THEN 'attributed'
                   ELSE 'unattributed'
               END,
                   settlement_stage = 'estimated',
                   is_finalized = FALSE,
                   finalized_at = NULL
        """))

        # Connect an existing one-to-one fulfillment when present.
        op.execute(sa.text("""
            UPDATE os_settlement_lines
               SET fulfillment_id = (
                   SELECT f.id
                     FROM os_fulfillments f
                    WHERE f.order_item_id = os_settlement_lines.order_item_id
               )
             WHERE fulfillment_id IS NULL
        """))

        # Unknown commercial facts become NULL in the ledger as well.
        if "os_offer_verifications" in tables:
            op.execute(sa.text("""
                UPDATE os_settlement_lines
                   SET supply_cost_krw = NULL
                 WHERE EXISTS (
                     SELECT 1
                       FROM os_sales_order_items i
                       JOIN os_offer_verifications v ON v.offer_id = i.supplier_offer_id
                      WHERE i.id = os_settlement_lines.order_item_id
                        AND v.price_known = FALSE
                 )
            """))
            op.execute(sa.text("""
                UPDATE os_settlement_lines
                   SET shipping_cost_krw = NULL
                 WHERE EXISTS (
                     SELECT 1
                       FROM os_sales_order_items i
                       JOIN os_offer_verifications v ON v.offer_id = i.supplier_offer_id
                      WHERE i.id = os_settlement_lines.order_item_id
                        AND v.shipping_fee_known = FALSE
                 )
            """))

        # Recalculate the provisional number only from values that are present;
        # the finalization gate still blocks confirmation while required facts
        # are NULL or ad attribution is unresolved.
        op.execute(sa.text("""
            UPDATE os_settlement_lines
               SET net_profit_krw =
                   COALESCE(gross_revenue_krw, 0)
                   - COALESCE(supply_cost_krw, 0)
                   - COALESCE(platform_fee_krw, 0)
                   - COALESCE(shipping_cost_krw, 0)
                   - COALESCE(ad_cost_krw, 0)
                   - COALESCE(return_cost_krw, 0)
                   - COALESCE(tax_cost_krw, 0)
                   - COALESCE(other_cost_krw, 0)
        """))

    # ------------------------------------------------------------------
    # Learning facts carry explicit confirmed-profit provenance.
    # ------------------------------------------------------------------
    if "os_learning_signals" in tables:
        _add_column_if_missing(
            "os_learning_signals",
            sa.Column("supplier_id", sa.Integer(), sa.ForeignKey("os_suppliers.id", ondelete="SET NULL"), nullable=True),
        )
        _add_column_if_missing(
            "os_learning_signals",
            sa.Column(
                "order_item_id",
                sa.Integer(),
                sa.ForeignKey("os_sales_order_items.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        _add_column_if_missing(
            "os_learning_signals",
            sa.Column("confirmed_net_profit_krw", _money_type(), nullable=True),
        )
        _add_column_if_missing("os_learning_signals", sa.Column("return_rate_bps", sa.Integer(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("shipping_delay_hours", sa.Integer(), nullable=True))
        _add_column_if_missing(
            "os_learning_signals",
            sa.Column("metrics_json", sa.Text(), nullable=False, server_default="{}"),
        )
        for name in ("supplier_id", "order_item_id"):
            _create_index_if_missing(f"ix_os_learning_signals_{name}", "os_learning_signals", [name])
        _alter_money_columns("os_learning_signals", ("value_int", "confirmed_net_profit_krw"))

    # ------------------------------------------------------------------
    # Transactional outbox execution contract.
    # ------------------------------------------------------------------
    if "os_outbox_events" in tables:
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("queue_name", sa.String(80), nullable=False, server_default="default"),
        )
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("is_dangerous", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("idempotency_key", sa.String(180), nullable=False, server_default=""),
        )
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("published_at", sa.DateTime(), nullable=True),
        )
        op.execute(sa.text("""
            UPDATE os_outbox_events
               SET idempotency_key = event_key
             WHERE idempotency_key = ''
        """))
        for name in ("queue_name", "is_dangerous", "idempotency_key", "published_at"):
            _create_index_if_missing(f"ix_os_outbox_events_{name}", "os_outbox_events", [name])

        # event_key is already unique. idempotency_key is now a named alias that
        # downstream queue workers can use without exposing event implementation.
        if "uq_os_outbox_events_idempotency_key" not in {
            str(x.get("name") or "")
            for x in sa.inspect(op.get_bind()).get_unique_constraints("os_outbox_events")
        }:
            with op.batch_alter_table("os_outbox_events") as batch:
                batch.create_unique_constraint(
                    "uq_os_outbox_events_idempotency_key",
                    ["idempotency_key"],
                )


def downgrade() -> None:
    # Expand-contract rollback intentionally keeps columns/data to avoid losing
    # verification and accounting provenance. Application code can be rolled back
    # safely because all added columns are additive and legacy fields remain.
    pass
