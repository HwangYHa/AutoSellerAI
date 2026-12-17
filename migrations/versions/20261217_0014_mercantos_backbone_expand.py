"""MercantOS PostgreSQL 17 backbone expand phase

Revision ID: 20261217_0014
Revises: 20261215_0013
Create Date: 2026-12-17

This is intentionally an expand migration. Existing compatibility columns are
kept while canonical verified-fact, item-fulfillment and settlement fields are
introduced and backfilled. Destructive contract cleanup is deferred.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261217_0014"
down_revision: Union[str, None] = "20261215_0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


JSON_DOCUMENT = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def _columns(table_name: str) -> set[str]:
    return {row["name"] for row in sa.inspect(op.get_bind()).get_columns(table_name)}


def _add_column_if_missing(table_name: str, column: sa.Column) -> None:
    if column.name in _columns(table_name):
        return
    with op.batch_alter_table(table_name) as batch:
        batch.add_column(column)


def _create_index_if_missing(name: str, table_name: str, columns: list[str], *, unique: bool = False) -> None:
    indexes = {row["name"] for row in sa.inspect(op.get_bind()).get_indexes(table_name)}
    if name not in indexes:
        op.create_index(name, table_name, columns, unique=unique)


def _alter_money(table_name: str, column_name: str, *, nullable: bool | None = None) -> None:
    cols = {row["name"]: row for row in sa.inspect(op.get_bind()).get_columns(table_name)}
    row = cols.get(column_name)
    if not row:
        return
    kwargs = {
        "existing_type": row["type"],
        "type_": sa.BigInteger(),
        "existing_nullable": bool(row.get("nullable", True)),
    }
    if nullable is not None:
        kwargs["nullable"] = nullable
    with op.batch_alter_table(table_name) as batch:
        batch.alter_column(column_name, **kwargs)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    # Supplier / product / option expansion.
    if "os_suppliers" in tables:
        _add_column_if_missing(
            "os_suppliers",
            sa.Column("adapter_key", sa.String(120), nullable=False, server_default=""),
        )
        bind.execute(sa.text(
            "UPDATE os_suppliers SET adapter_key = code "
            "WHERE adapter_key IS NULL OR adapter_key = ''"
        ))
        _create_index_if_missing("ix_os_suppliers_adapter_key", "os_suppliers", ["adapter_key"])

        supplier_rows = [
            ("onchannel", "온채널"),
            ("ownerclan", "오너클랜"),
            ("domeggook", "도매꾹"),
            ("domeme", "도매매"),
        ]
        for code, name in supplier_rows:
            exists = bind.execute(
                sa.text("SELECT 1 FROM os_suppliers WHERE code = :code LIMIT 1"),
                {"code": code},
            ).first()
            if not exists:
                bind.execute(
                    sa.text(
                        "INSERT INTO os_suppliers "
                        "(code, name, adapter_key, enabled, capabilities_json, connection_status, created_at, updated_at) "
                        "VALUES (:code, :name, :adapter_key, :enabled, :capabilities, :status, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                    ),
                    {
                        "code": code,
                        "name": name,
                        "adapter_key": code,
                        "enabled": True,
                        "capabilities": "[]",
                        "status": "unknown",
                    },
                )

    if "os_products" in tables:
        _add_column_if_missing("os_products", sa.Column("attributes_json", JSON_DOCUMENT, nullable=True))
        bind.execute(sa.text(
            "UPDATE os_products SET attributes_json = :empty WHERE attributes_json IS NULL"
        ), {"empty": {}})

    if "os_product_variants" in tables:
        _add_column_if_missing(
            "os_product_variants",
            sa.Column("option_values_json", JSON_DOCUMENT, nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_product_variants SET option_values_json = :empty WHERE option_values_json IS NULL"
        ), {"empty": {}})

    # Critical unknown != zero rule.
    if "os_supplier_offers" in tables:
        _alter_money("os_supplier_offers", "supply_price_krw", nullable=True)
        _alter_money("os_supplier_offers", "shipping_fee_krw", nullable=True)
        if "os_offer_verifications" in tables:
            bind.execute(sa.text(
                "UPDATE os_supplier_offers AS o SET supply_price_krw = NULL "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM os_offer_verifications AS v "
                "WHERE v.offer_id = o.id AND v.price_known IS TRUE)"
            ))
            bind.execute(sa.text(
                "UPDATE os_supplier_offers AS o SET shipping_fee_krw = NULL "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM os_offer_verifications AS v "
                "WHERE v.offer_id = o.id AND v.shipping_fee_known IS TRUE)"
            ))
            bind.execute(sa.text(
                "UPDATE os_supplier_offers AS o SET stock_qty = NULL "
                "WHERE NOT EXISTS ("
                "SELECT 1 FROM os_offer_verifications AS v "
                "WHERE v.offer_id = o.id AND v.stock_known IS TRUE)"
            ))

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
        _add_column_if_missing(
            "os_offer_verifications",
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        )
        old = _columns("os_offer_verifications")
        if "variant_identity_verified" in old:
            bind.execute(sa.text(
                "UPDATE os_offer_verifications "
                "SET option_id_known = variant_identity_verified"
            ))
        if "authenticity_evidence_available" in old:
            bind.execute(sa.text(
                "UPDATE os_offer_verifications "
                "SET authenticity_verified = authenticity_evidence_available"
            ))
        if "note" in old:
            bind.execute(sa.text(
                "UPDATE os_offer_verifications SET notes = note WHERE notes = ''"
            ))
        bind.execute(sa.text(
            "UPDATE os_offer_verifications SET verification_status = "
            "CASE WHEN price_known IS TRUE "
            "AND shipping_fee_known IS TRUE "
            "AND stock_known IS TRUE "
            "AND moq_known IS TRUE "
            "AND option_id_known IS TRUE "
            "AND online_sale_allowed IS TRUE "
            "AND authenticity_verified IS TRUE "
            "THEN 'verified' ELSE 'needs_review' END"
        ))
        _create_index_if_missing(
            "ix_os_offer_verifications_verification_status",
            "os_offer_verifications",
            ["verification_status"],
        )

    # Listing / order item linkage.
    if "os_listings" in tables:
        _alter_money("os_listings", "sale_price_krw")
    if "os_listing_variants" in tables:
        _alter_money("os_listing_variants", "sale_price_krw")
        _add_column_if_missing(
            "os_listing_variants",
            sa.Column("active_supplier_offer_id", sa.Integer(), nullable=True),
        )
        with op.batch_alter_table("os_listing_variants") as batch:
            fks = {fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("os_listing_variants")}
            if "fk_os_listing_variants_active_supplier_offer_id_os_supplier_offers" not in fks:
                batch.create_foreign_key(
                    "fk_os_listing_variants_active_supplier_offer_id_os_supplier_offers",
                    "os_supplier_offers",
                    ["active_supplier_offer_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        _create_index_if_missing(
            "ix_os_listing_variants_active_supplier_offer_id",
            "os_listing_variants",
            ["active_supplier_offer_id"],
        )

    if "os_sales_orders" in tables:
        _add_column_if_missing(
            "os_sales_orders",
            sa.Column("buyer_masked_ref", sa.String(180), nullable=False, server_default=""),
        )
        _add_column_if_missing(
            "os_sales_orders",
            sa.Column("raw_payload_hash", sa.String(64), nullable=False, server_default=""),
        )
        _create_index_if_missing("ix_os_sales_orders_buyer_masked_ref", "os_sales_orders", ["buyer_masked_ref"])
        _create_index_if_missing("ix_os_sales_orders_raw_payload_hash", "os_sales_orders", ["raw_payload_hash"])

    if "os_sales_order_items" in tables:
        _alter_money("os_sales_order_items", "unit_sale_price_krw")
        _add_column_if_missing(
            "os_sales_order_items",
            sa.Column("listing_variant_id", sa.Integer(), nullable=True),
        )
        _add_column_if_missing(
            "os_sales_order_items",
            sa.Column("line_gross_krw", sa.BigInteger(), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_sales_order_items SET quantity = 1 "
            "WHERE quantity IS NULL OR quantity <= 0"
        ))
        bind.execute(sa.text(
            "UPDATE os_sales_order_items SET line_gross_krw = "
            "CAST(unit_sale_price_krw AS BIGINT) * CAST(quantity AS BIGINT) "
            "WHERE line_gross_krw IS NULL"
        ))
        with op.batch_alter_table("os_sales_order_items") as batch:
            fks = {fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("os_sales_order_items")}
            if "fk_os_sales_order_items_listing_variant_id_os_listing_variants" not in fks:
                batch.create_foreign_key(
                    "fk_os_sales_order_items_listing_variant_id_os_listing_variants",
                    "os_listing_variants",
                    ["listing_variant_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        _create_index_if_missing(
            "ix_os_sales_order_items_listing_variant_id",
            "os_sales_order_items",
            ["listing_variant_id"],
        )

    if "os_approval_requests" in tables:
        _add_column_if_missing(
            "os_approval_requests",
            sa.Column("planner_mode", sa.String(30), nullable=False, server_default="deterministic"),
        )
        _create_index_if_missing(
            "ix_os_approval_requests_planner_mode",
            "os_approval_requests",
            ["planner_mode"],
        )

    if "os_fulfillments" in tables:
        _alter_money("os_fulfillments", "supply_cost_krw", nullable=True)
        _alter_money("os_fulfillments", "shipping_cost_krw", nullable=True)
        _add_column_if_missing("os_fulfillments", sa.Column("supplier_id", sa.Integer(), nullable=True))
        _add_column_if_missing("os_fulfillments", sa.Column("approval_id", sa.Integer(), nullable=True))
        _add_column_if_missing("os_fulfillments", sa.Column("idempotency_key", sa.String(180), nullable=True))
        bind.execute(sa.text(
            "UPDATE os_fulfillments SET supplier_id = ("
            "SELECT supplier_id FROM os_supplier_offers o "
            "WHERE o.id = os_fulfillments.supplier_offer_id"
            ") WHERE supplier_id IS NULL AND supplier_offer_id IS NOT NULL"
        ))
        bind.execute(sa.text(
            "UPDATE os_fulfillments SET supply_cost_krw = NULL "
            "WHERE supply_cost_krw = 0 AND status IN ('pending_approval','approved','ordering')"
        ))
        bind.execute(sa.text(
            "UPDATE os_fulfillments SET shipping_cost_krw = NULL "
            "WHERE shipping_cost_krw = 0 AND status IN ('pending_approval','approved','ordering')"
        ))
        fk_names = {fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("os_fulfillments")}
        with op.batch_alter_table("os_fulfillments") as batch:
            if "fk_os_fulfillments_supplier_id_os_suppliers" not in fk_names:
                batch.create_foreign_key(
                    "fk_os_fulfillments_supplier_id_os_suppliers",
                    "os_suppliers",
                    ["supplier_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
            if "fk_os_fulfillments_approval_id_os_approval_requests" not in fk_names:
                batch.create_foreign_key(
                    "fk_os_fulfillments_approval_id_os_approval_requests",
                    "os_approval_requests",
                    ["approval_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        _create_index_if_missing("ix_os_fulfillments_supplier_id", "os_fulfillments", ["supplier_id"])
        _create_index_if_missing("ix_os_fulfillments_approval_id", "os_fulfillments", ["approval_id"])
        _create_index_if_missing("ix_os_fulfillments_idempotency_key", "os_fulfillments", ["idempotency_key"], unique=True)

    # Canonical estimated/confirmed integer-KRW ledger.
    if "os_settlement_lines" in tables:
        for name in (
            "gross_revenue_krw",
            "supply_cost_krw",
            "platform_fee_krw",
            "shipping_cost_krw",
            "ad_cost_krw",
            "return_cost_krw",
            "tax_cost_krw",
            "net_profit_krw",
        ):
            _alter_money(
                "os_settlement_lines",
                name,
                nullable=name in {
                    "supply_cost_krw",
                    "platform_fee_krw",
                    "net_profit_krw",
                },
            )

        _add_column_if_missing("os_settlement_lines", sa.Column("fulfillment_id", sa.Integer(), nullable=True))
        _add_column_if_missing("os_settlement_lines", sa.Column("gross_sales_krw", sa.BigInteger(), nullable=True))
        _add_column_if_missing("os_settlement_lines", sa.Column("supplier_shipping_krw", sa.BigInteger(), nullable=True))
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("ad_cost_attribution_status", sa.String(30), nullable=False, server_default="unattributed"),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("other_cost_krw", sa.BigInteger(), nullable=False, server_default="0"),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("settlement_stage", sa.String(30), nullable=False, server_default="estimated"),
        )
        _add_column_if_missing(
            "os_settlement_lines",
            sa.Column("is_finalized", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        _add_column_if_missing("os_settlement_lines", sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))

        bind.execute(sa.text(
            "UPDATE os_settlement_lines SET gross_sales_krw = gross_revenue_krw "
            "WHERE gross_sales_krw IS NULL AND gross_revenue_krw > 0"
        ))
        bind.execute(sa.text(
            "UPDATE os_settlement_lines SET supplier_shipping_krw = shipping_cost_krw "
            "WHERE supplier_shipping_krw IS NULL AND shipping_cost_krw > 0"
        ))
        bind.execute(sa.text(
            "UPDATE os_settlement_lines SET settlement_stage = 'estimated', "
            "is_finalized = FALSE, finalized_at = NULL, "
            "ad_cost_attribution_status = 'unattributed'"
        ))
        bind.execute(sa.text(
            "UPDATE os_settlement_lines SET fulfillment_id = ("
            "SELECT f.id FROM os_fulfillments f "
            "WHERE f.order_item_id = os_settlement_lines.order_item_id"
            ") WHERE fulfillment_id IS NULL"
        ))

        fk_names = {fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("os_settlement_lines")}
        with op.batch_alter_table("os_settlement_lines") as batch:
            if "fk_os_settlement_lines_fulfillment_id_os_fulfillments" not in fk_names:
                batch.create_foreign_key(
                    "fk_os_settlement_lines_fulfillment_id_os_fulfillments",
                    "os_fulfillments",
                    ["fulfillment_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        for name in ("fulfillment_id", "ad_cost_attribution_status", "settlement_stage", "is_finalized", "finalized_at"):
            _create_index_if_missing(f"ix_os_settlement_lines_{name}", "os_settlement_lines", [name])

    if "os_learning_signals" in tables:
        _alter_money("os_learning_signals", "value_int")
        _add_column_if_missing("os_learning_signals", sa.Column("supplier_id", sa.Integer(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("order_item_id", sa.Integer(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("confirmed_net_profit_krw", sa.BigInteger(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("return_rate_bps", sa.Integer(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("shipping_delay_hours", sa.Integer(), nullable=True))
        _add_column_if_missing("os_learning_signals", sa.Column("metrics_json", JSON_DOCUMENT, nullable=True))
        _add_column_if_missing(
            "os_learning_signals",
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        )
        bind.execute(sa.text(
            "UPDATE os_learning_signals SET metrics_json = :empty WHERE metrics_json IS NULL"
        ), {"empty": {}})
        bind.execute(sa.text(
            "UPDATE os_learning_signals SET created_at = observed_at WHERE created_at IS NULL"
        ))
        fk_names = {fk.get("name") for fk in sa.inspect(bind).get_foreign_keys("os_learning_signals")}
        with op.batch_alter_table("os_learning_signals") as batch:
            if "fk_os_learning_signals_supplier_id_os_suppliers" not in fk_names:
                batch.create_foreign_key(
                    "fk_os_learning_signals_supplier_id_os_suppliers",
                    "os_suppliers",
                    ["supplier_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
            if "fk_os_learning_signals_order_item_id_os_sales_order_items" not in fk_names:
                batch.create_foreign_key(
                    "fk_os_learning_signals_order_item_id_os_sales_order_items",
                    "os_sales_order_items",
                    ["order_item_id"],
                    ["id"],
                    ondelete="SET NULL",
                )
        _create_index_if_missing("ix_os_learning_signals_supplier_id", "os_learning_signals", ["supplier_id"])
        _create_index_if_missing("ix_os_learning_signals_order_item_id", "os_learning_signals", ["order_item_id"])

    if "os_outbox_events" in tables:
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("queue_name", sa.String(40), nullable=False, server_default=""),
        )
        _add_column_if_missing(
            "os_outbox_events",
            sa.Column("is_dangerous", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        bind.execute(sa.text(
            "UPDATE os_outbox_events SET queue_name = CASE event_type "
            "WHEN 'marketplace.listing.publish' THEN 'dangerous' "
            "WHEN 'supplier.order.create' THEN 'dangerous' "
            "WHEN 'marketplace.price.update' THEN 'pricing' "
            "WHEN 'marketplace.stock.update' THEN 'inventory' "
            "WHEN 'marketplace.tracking.register' THEN 'fulfillment' "
            "WHEN 'automation.event.evaluate' THEN 'automation' "
            "ELSE queue_name END"
        ))
        bind.execute(sa.text(
            "UPDATE os_outbox_events SET is_dangerous = CASE "
            "WHEN queue_name = 'dangerous' THEN TRUE ELSE FALSE END"
        ))
        _create_index_if_missing("ix_os_outbox_events_queue_name", "os_outbox_events", ["queue_name"])
        _create_index_if_missing("ix_os_outbox_events_is_dangerous", "os_outbox_events", ["is_dangerous"])


def downgrade() -> None:
    # Expand migration downgrade deliberately removes only newly introduced
    # columns/indexes. Historical unknown-vs-zero cleanup is not reversed because
    # reconstructing unverified numeric guesses would reintroduce unsafe data.
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    def drop_index_if_present(table: str, name: str) -> None:
        indexes = {row["name"] for row in sa.inspect(bind).get_indexes(table)}
        if name in indexes:
            op.drop_index(name, table_name=table)

    if "os_outbox_events" in tables:
        drop_index_if_present("os_outbox_events", "ix_os_outbox_events_is_dangerous")
        drop_index_if_present("os_outbox_events", "ix_os_outbox_events_queue_name")
        with op.batch_alter_table("os_outbox_events") as batch:
            for name in ("is_dangerous", "queue_name"):
                if name in _columns("os_outbox_events"):
                    batch.drop_column(name)

    # Downgrade of the remaining expand fields is intentionally conservative.
    # Production rollback should deploy the previous application against the
    # superset schema rather than destructively dropping evidence columns.
