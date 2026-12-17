"""Canonical Seller OS v3 relational model.

This schema intentionally uses new ``os_*`` tables so the application can migrate
from the legacy schema without destructive in-place changes.  The v3 spine is:

Supplier -> Product/Variant -> SupplierOffer -> Listing/Variant ->
SalesOrder/Item -> Fulfillment -> SettlementLine -> LearningSignal

Every external side effect is additionally represented by ApprovalRequest and
OperationExecution.  Background work is represented by BackgroundTask.

Money is stored as integer KRW to avoid floating point accounting drift.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.time_utils import utcnow
from app.security.data_protection import EncryptedText


JSON_DOCUMENT = JSON().with_variant(JSONB(), "postgresql")


def _utcnow() -> datetime:
    return datetime.utcnow()


class OSSupplier(Base):
    __tablename__ = "os_suppliers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    adapter_key: Mapped[str] = mapped_column(String(120), default="", index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # search|detail|stock|order|cancel|tracking|dropship as JSON string list
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]")
    connection_status: Mapped[str] = mapped_column(String(30), default="unknown", index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class OSProduct(Base):
    __tablename__ = "os_products"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    sku: Mapped[str] = mapped_column(String(140), index=True)
    name: Mapped[str] = mapped_column(String(400))
    brand: Mapped[str] = mapped_column(String(160), default="", index=True)
    category: Mapped[str] = mapped_column(String(240), default="", index=True)
    origin: Mapped[str] = mapped_column(String(120), default="")
    material: Mapped[str] = mapped_column(String(240), default="")
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft | review | ready | active | paused | archived
    product_type: Mapped[str] = mapped_column(String(30), default="dropship", index=True)
    # dropship | stocked
    content_json: Mapped[str] = mapped_column(Text, default="{}")
    attributes_json: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku", name="uq_os_products_tenant_sku"),
    )


class OSProductVariant(Base):
    __tablename__ = "os_product_variants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("os_products.id", ondelete="CASCADE"), index=True)
    sku: Mapped[str] = mapped_column(String(180), index=True)
    option_key: Mapped[str] = mapped_column(String(300), default="")
    option_json: Mapped[str] = mapped_column(Text, default="{}")
    option_values_json: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    barcode: Mapped[str] = mapped_column(String(100), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("product_id", "sku", name="uq_os_variant_product_sku"),
        UniqueConstraint("product_id", "option_key", name="uq_os_variant_product_option"),
    )


class OSSupplierOffer(Base):
    __tablename__ = "os_supplier_offers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    supplier_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_supplier_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    supplier_id: Mapped[int] = mapped_column(ForeignKey("os_suppliers.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("os_products.id", ondelete="CASCADE"), index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("os_product_variants.id", ondelete="CASCADE"), nullable=True, index=True)
    supplier_product_id: Mapped[str] = mapped_column(String(220), index=True)
    supplier_variant_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    source_url: Mapped[str] = mapped_column(Text, default="")
    supply_price_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shipping_fee_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moq: Mapped[int] = mapped_column(Integer, default=1)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint(
            "supplier_id", "supplier_product_id", "supplier_variant_id",
            name="uq_os_supplier_offer_identity",
        ),
        Index("ix_os_offer_product_status", "product_id", "status"),
        CheckConstraint(
            "supply_price_krw IS NULL OR supply_price_krw > 0",
            name="supply_price_positive_or_unknown",
        ),
        CheckConstraint(
            "shipping_fee_krw IS NULL OR shipping_fee_krw >= 0",
            name="shipping_fee_nonnegative_or_unknown",
        ),
        CheckConstraint(
            "stock_qty IS NULL OR stock_qty >= 0",
            name="stock_nonnegative_or_unknown",
        ),
        CheckConstraint("moq >= 1", name="moq_positive"),
    )


class OSListing(Base):
    __tablename__ = "os_listings"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    marketplace_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_marketplace_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(ForeignKey("os_products.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    account_key: Mapped[str] = mapped_column(String(80), default="default", index=True)
    external_product_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft | pending_approval | publishing | active | paused | failed | archived
    sale_price_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    title: Mapped[str] = mapped_column(String(500), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("product_id", "platform", "account_key", name="uq_os_listing_product_platform"),
        UniqueConstraint("tenant_id", "platform", "account_key", "external_product_id", name="uq_os_listing_external_tenant"),
    )


class OSListingVariant(Base):
    __tablename__ = "os_listing_variants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("os_listings.id", ondelete="CASCADE"), index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("os_product_variants.id", ondelete="SET NULL"), nullable=True, index=True)
    active_supplier_offer_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_supplier_offers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    external_item_id: Mapped[str] = mapped_column(String(220), index=True)
    external_parent_item_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    sale_price_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    stock_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        UniqueConstraint("listing_id", "external_item_id", name="uq_os_listing_variant_external"),
    )


class OSSalesOrder(Base):
    __tablename__ = "os_sales_orders"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    marketplace_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_marketplace_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(40), index=True)
    account_key: Mapped[str] = mapped_column(String(80), default="default", index=True)
    external_order_id: Mapped[str] = mapped_column(String(220), index=True)
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    # new | exception | ready_to_fulfill | fulfilling | shipped | completed | cancelled
    buyer_name: Mapped[str] = mapped_column(EncryptedText(), default="")
    receiver_name: Mapped[str] = mapped_column(EncryptedText(), default="")
    receiver_phone: Mapped[str] = mapped_column(EncryptedText(), default="")
    shipping_address: Mapped[str] = mapped_column(EncryptedText(), default="")
    shipping_message: Mapped[str] = mapped_column(EncryptedText(), default="")
    buyer_masked_ref: Mapped[str] = mapped_column(String(180), default="", index=True)
    raw_payload_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "platform", "account_key", "external_order_id", name="uq_os_sales_order_external_tenant"),
    )


class OSSalesOrderItem(Base):
    __tablename__ = "os_sales_order_items"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("os_sales_orders.id", ondelete="CASCADE"), index=True)
    external_item_id: Mapped[str] = mapped_column(String(220), index=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("os_products.id", ondelete="SET NULL"), nullable=True, index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("os_product_variants.id", ondelete="SET NULL"), nullable=True, index=True)
    listing_id: Mapped[int | None] = mapped_column(ForeignKey("os_listings.id", ondelete="SET NULL"), nullable=True, index=True)
    listing_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_listing_variants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    supplier_offer_id: Mapped[int | None] = mapped_column(ForeignKey("os_supplier_offers.id", ondelete="SET NULL"), nullable=True, index=True)
    product_name: Mapped[str] = mapped_column(String(400), default="")
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_sale_price_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    line_gross_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    # new | exception | ready | approved | ordered | shipped | completed | cancelled
    exception_code: Mapped[str] = mapped_column(String(80), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("order_id", "external_item_id", name="uq_os_order_item_external"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("line_gross_krw >= 0", name="line_gross_nonnegative"),
    )


class OSApprovalRequest(Base):
    __tablename__ = "os_approval_requests"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str] = mapped_column(String(120), index=True)
    payload_hash: Mapped[str] = mapped_column(String(64), index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    summary: Mapped[str] = mapped_column(String(500), default="")
    risk_level: Mapped[str] = mapped_column(String(20), default="high", index=True)
    planner_mode: Mapped[str] = mapped_column(String(30), default="deterministic", index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    # pending | approved | rejected | consumed | expired | cancelled
    requested_by: Mapped[str] = mapped_column(String(120), default="system")
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        Index("ix_os_approval_pending", "status", "risk_level", "requested_at"),
        CheckConstraint(
            "planner_mode IN ('llm','deterministic')",
            name="planner_mode_valid",
        ),
    )


class OSOperationExecution(Base):
    __tablename__ = "os_operation_executions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str] = mapped_column(String(120), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("os_approval_requests.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    # pending | running | succeeded | failed | cancelled
    request_json: Mapped[str] = mapped_column(Text, default="{}")
    response_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


class OSFulfillment(Base):
    __tablename__ = "os_fulfillments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    supplier_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_suppliers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    supplier_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_supplier_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), unique=True, index=True)
    approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_approval_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    supplier_offer_id: Mapped[int | None] = mapped_column(ForeignKey("os_supplier_offers.id", ondelete="SET NULL"), nullable=True, index=True)
    supplier_code: Mapped[str] = mapped_column(String(50), default="", index=True)
    supplier_order_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending_approval", index=True)
    # pending_approval | approved | ordering | ordered | shipping | shipped | completed | failed | cancelled
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    supply_cost_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shipping_cost_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    delivery_company: Mapped[str] = mapped_column(String(80), default="")
    tracking_number: Mapped[str] = mapped_column(String(140), default="", index=True)
    invoice_registered: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    failure_code: Mapped[str] = mapped_column(String(80), default="", index=True)
    failure_message: Mapped[str] = mapped_column(Text, default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(180), nullable=True, unique=True, index=True)
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class OSSettlementLine(Base):
    __tablename__ = "os_settlement_lines"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), unique=True, index=True
    )
    fulfillment_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_fulfillments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    platform: Mapped[str] = mapped_column(String(40), index=True)

    # Canonical integer-KRW ledger. NULL means unknown/not yet confirmed, never zero.
    gross_sales_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    supply_cost_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    platform_fee_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    supplier_shipping_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ad_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    ad_cost_attribution_status: Mapped[str] = mapped_column(
        String(30), default="unattributed", index=True
    )
    return_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    other_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    net_profit_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    settlement_stage: Mapped[str] = mapped_column(String(30), default="estimated", index=True)
    is_finalized: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    # Expand-contract compatibility columns. New code writes both until the old
    # read models are fully migrated.
    gross_revenue_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(30), default="estimated", index=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    __table_args__ = (
        CheckConstraint(
            "ad_cost_attribution_status IN ('not_run','unattributed','attributed')",
            name="ad_attribution_valid",
        ),
        CheckConstraint(
            "settlement_stage IN ('estimated','confirmed')",
            name="settlement_stage_valid",
        ),
        CheckConstraint(
            "NOT is_finalized OR settlement_stage = 'confirmed'",
            name="finalized_requires_confirmed",
        ),
        CheckConstraint(
            "NOT is_finalized OR ("
            "gross_sales_krw IS NOT NULL AND "
            "supply_cost_krw IS NOT NULL AND "
            "platform_fee_krw IS NOT NULL AND "
            "supplier_shipping_krw IS NOT NULL AND "
            "ad_cost_attribution_status <> 'unattributed' AND "
            "net_profit_krw = gross_sales_krw - supply_cost_krw - "
            "platform_fee_krw - supplier_shipping_krw - ad_cost_krw - "
            "return_cost_krw - tax_cost_krw - other_cost_krw"
            ")",
            name="finalized_financials_complete",
        ),
    )


class OSLearningSignal(Base):
    __tablename__ = "os_learning_signals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    product_id: Mapped[int | None] = mapped_column(ForeignKey("os_products.id", ondelete="CASCADE"), nullable=True, index=True)
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("os_product_variants.id", ondelete="CASCADE"), nullable=True, index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("os_suppliers.id", ondelete="SET NULL"), nullable=True, index=True)
    order_item_id: Mapped[int | None] = mapped_column(ForeignKey("os_sales_order_items.id", ondelete="SET NULL"), nullable=True, index=True)
    listing_id: Mapped[int | None] = mapped_column(ForeignKey("os_listings.id", ondelete="CASCADE"), nullable=True, index=True)
    signal_type: Mapped[str] = mapped_column(String(80), index=True)
    confirmed_net_profit_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    return_rate_bps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shipping_delay_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metrics_json: Mapped[dict] = mapped_column(JSON_DOCUMENT, default=dict)
    # Legacy generic signal fields remain during expand-contract migration.
    value_int: Mapped[int] = mapped_column(BigInteger, default=0)
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OSBackgroundTask(Base):
    __tablename__ = "os_background_tasks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    task_key: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    task_type: Mapped[str] = mapped_column(String(80), index=True)
    queue_name: Mapped[str] = mapped_column(String(40), default="default", index=True)
    dedupe_key: Mapped[str] = mapped_column(String(180), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    # queued | running | succeeded | failed | cancelled
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)


class OSSyncCursor(Base):
    __tablename__ = "os_sync_cursors"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    source: Mapped[str] = mapped_column(String(60), index=True)
    scope: Mapped[str] = mapped_column(String(100), index=True)
    cursor_value: Mapped[str] = mapped_column(Text, default="")
    watermark: Mapped[str] = mapped_column(String(120), default="")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("source", "scope", name="uq_os_sync_cursor_source_scope"),
    )


class OSAuditEvent(Base):
    __tablename__ = "os_audit_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    actor: Mapped[str] = mapped_column(String(120), default="system", index=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), default="", index=True)
    entity_id: Mapped[str] = mapped_column(String(120), default="", index=True)
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
