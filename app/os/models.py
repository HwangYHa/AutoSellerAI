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
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime
from app.os.saas_models import DEFAULT_TENANT_ID
from app.security.data_protection import EncryptedText


def _utcnow() -> datetime:
    return datetime.utcnow()


class OSSupplier(Base):
    __tablename__ = "os_suppliers"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # search|detail|stock|order|cancel|tracking|dropship as JSON string list
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]")
    connection_status: Mapped[str] = mapped_column(String(30), default="unknown", index=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)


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
    # Legacy compatibility classification. New fulfillment behavior is controlled
    # by fulfillment_mode so sourcing/category semantics do not leak into execution.
    fulfillment_mode: Mapped[str] = mapped_column(String(30), default="dropship", index=True)
    # dropship | stocked | made_to_order | oem | manual
    content_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "sku", name="uq_os_products_tenant_sku"),
        CheckConstraint(
            "fulfillment_mode IN ('dropship','stocked','made_to_order','oem','manual')",
            name="ck_os_product_fulfillment_mode",
        ),
    )


class OSProductVariant(Base):
    __tablename__ = "os_product_variants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("os_products.id", ondelete="CASCADE"), index=True)
    sku: Mapped[str] = mapped_column(String(180), index=True)
    option_key: Mapped[str] = mapped_column(String(300), default="")
    option_json: Mapped[str] = mapped_column(Text, default="{}")
    barcode: Mapped[str] = mapped_column(String(100), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)

    # Non-dropship fulfillment facts. Unknown is NULL + *_known=False; a verified
    # zero remains a valid known fact.
    fulfillment_unit_cost_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fulfillment_shipping_cost_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fulfillment_stock_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fulfillment_reserved_qty: Mapped[int] = mapped_column(Integer, default=0)
    fulfillment_unit_cost_known: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    fulfillment_shipping_cost_known: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    fulfillment_stock_known: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    fulfillment_lead_time_days: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("product_id", "sku", name="uq_os_variant_product_sku"),
        UniqueConstraint("product_id", "option_key", name="uq_os_variant_product_option"),
        CheckConstraint(
            "fulfillment_unit_cost_krw IS NULL OR fulfillment_unit_cost_krw >= 0",
            name="ck_os_variant_fulfillment_unit_cost_nonnegative",
        ),
        CheckConstraint(
            "fulfillment_shipping_cost_krw IS NULL OR fulfillment_shipping_cost_krw >= 0",
            name="ck_os_variant_fulfillment_shipping_nonnegative",
        ),
        CheckConstraint(
            "fulfillment_stock_qty IS NULL OR fulfillment_stock_qty >= 0",
            name="ck_os_variant_fulfillment_stock_nonnegative",
        ),
        CheckConstraint(
            "fulfillment_reserved_qty >= 0",
            name="ck_os_variant_fulfillment_reserved_nonnegative",
        ),
        CheckConstraint(
            "fulfillment_lead_time_days >= 0",
            name="ck_os_variant_fulfillment_lead_nonnegative",
        ),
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
    # Unknown commercial facts are NULL. Zero is reserved for a verified zero value.
    supply_price_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shipping_fee_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    stock_qty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "supplier_id", "supplier_product_id", "supplier_variant_id",
            name="uq_os_supplier_offer_identity",
        ),
        Index("ix_os_offer_product_status", "product_id", "status"),
        CheckConstraint("supply_price_krw IS NULL OR supply_price_krw > 0", name="ck_os_supplier_offer_supply_price_positive"),
        CheckConstraint("shipping_fee_krw IS NULL OR shipping_fee_krw >= 0", name="ck_os_supplier_offer_shipping_fee_nonnegative"),
        CheckConstraint("stock_qty IS NULL OR stock_qty >= 0", name="ck_os_supplier_offer_stock_nonnegative"),
        CheckConstraint("moq IS NULL OR moq >= 1", name="ck_os_supplier_offer_moq_positive"),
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
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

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
    last_synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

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
    shipping_address_detail: Mapped[str] = mapped_column(EncryptedText(), default="")
    shipping_postal_code: Mapped[str] = mapped_column(EncryptedText(), default="")
    shipping_message: Mapped[str] = mapped_column(EncryptedText(), default="")
    ordered_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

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
    line_gross_krw: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    fulfillment_mode: Mapped[str] = mapped_column(String(30), default="dropship", index=True)
    status: Mapped[str] = mapped_column(String(30), default="new", index=True)
    # new | exception | ready | approved | ordered | shipped | completed | cancelled
    exception_code: Mapped[str] = mapped_column(String(80), default="", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("order_id", "external_item_id", name="uq_os_order_item_external"),
        CheckConstraint("quantity > 0", name="ck_os_order_item_quantity_positive"),
        CheckConstraint("unit_sale_price_krw >= 0", name="ck_os_order_item_unit_price_nonnegative"),
        CheckConstraint("line_gross_krw IS NULL OR line_gross_krw >= 0", name="ck_os_order_item_line_gross_nonnegative"),
        CheckConstraint(
            "fulfillment_mode IN ('dropship','stocked','made_to_order','oem','manual')",
            name="ck_os_order_item_fulfillment_mode",
        ),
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
    correlation_id: Mapped[str] = mapped_column(String(160), default="", index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    summary: Mapped[str] = mapped_column(String(500), default="")
    risk_level: Mapped[str] = mapped_column(String(20), default="high", index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    # pending | approved | rejected | consumed | expired | cancelled
    requested_by: Mapped[str] = mapped_column(String(120), default="system")
    decided_by: Mapped[str] = mapped_column(String(120), default="")
    requested_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)

    __table_args__ = (
        Index("ix_os_approval_pending", "status", "risk_level", "requested_at"),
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
    correlation_id: Mapped[str] = mapped_column(String(160), default="", index=True)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("os_approval_requests.id", ondelete="SET NULL"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    # pending | running | succeeded | failed | cancelled
    request_json: Mapped[str] = mapped_column(Text, default="{}")
    response_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)


class OSFulfillment(Base):
    __tablename__ = "os_fulfillments"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    supplier_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_supplier_accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), unique=True, index=True)
    supplier_offer_id: Mapped[int | None] = mapped_column(ForeignKey("os_supplier_offers.id", ondelete="SET NULL"), nullable=True, index=True)
    approval_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_approval_requests.id", ondelete="SET NULL"), nullable=True, index=True
    )
    supplier_code: Mapped[str] = mapped_column(String(50), default="", index=True)
    supplier_order_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    fulfillment_mode: Mapped[str] = mapped_column(String(30), default="dropship", index=True)
    status: Mapped[str] = mapped_column(String(30), default="pending_approval", index=True)
    # pending_approval | approved | ordering | ordered | shipping | shipped | completed | failed | cancelled
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    supply_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    supply_cost_known: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    shipping_cost_known: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    inventory_reserved_qty: Mapped[int] = mapped_column(Integer, default=0)
    inventory_committed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    delivery_company: Mapped[str] = mapped_column(String(80), default="")
    tracking_number: Mapped[str] = mapped_column(String(140), default="", index=True)
    invoice_registered: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    failure_code: Mapped[str] = mapped_column(String(80), default="", index=True)
    failure_message: Mapped[str] = mapped_column(Text, default="")
    ordered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    shipped_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)


class OSSettlementLine(Base):
    """Order-item P&L summary.

    This row is mutable operational state. Immutable accounting facts are stored
    separately in OSSettlementEntry.
    """

    __tablename__ = "os_settlement_lines"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), unique=True, index=True)
    fulfillment_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_fulfillments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    platform: Mapped[str] = mapped_column(String(40), index=True)
    gross_revenue_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    supply_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    platform_fee_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    ad_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    return_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    other_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    net_profit_krw: Mapped[int] = mapped_column(BigInteger, default=0, index=True)

    # Legacy collection lifecycle retained for compatibility.
    status: Mapped[str] = mapped_column(String(30), default="estimated", index=True)
    # Truth lifecycle: estimated -> confirmed.
    settlement_stage: Mapped[str] = mapped_column(String(20), default="estimated", index=True)
    ad_cost_attribution_status: Mapped[str] = mapped_column(String(20), default="unattributed", index=True)
    is_finalized: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    settled_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    finalized_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint("settlement_stage IN ('estimated', 'confirmed')", name="ck_os_settlement_stage"),
        CheckConstraint(
            "ad_cost_attribution_status IN ('not_run', 'unattributed', 'attributed')",
            name="ck_os_settlement_ad_attribution",
        ),
        CheckConstraint(
            "(is_finalized = FALSE) OR (settlement_stage = 'confirmed' AND finalized_at IS NOT NULL)",
            name="ck_os_settlement_finalized_consistency",
        ),
    )


class OSSettlementEntry(Base):
    """Append-only accounting fact for one order item.

    amount_krw uses signed KRW: revenue/credits are positive, costs/debits are
    negative. entry_key provides source-level idempotency.
    """

    __tablename__ = "os_settlement_entries"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("os_sales_order_items.id", ondelete="CASCADE"), index=True
    )
    settlement_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_settlement_lines.id", ondelete="SET NULL"), nullable=True, index=True
    )
    fulfillment_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_fulfillments.id", ondelete="SET NULL"), nullable=True, index=True
    )
    entry_key: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    entry_type: Mapped[str] = mapped_column(String(40), index=True)
    amount_krw: Mapped[int] = mapped_column(BigInteger)
    source_type: Mapped[str] = mapped_column(String(60), default="", index=True)
    source_ref: Mapped[str] = mapped_column(String(240), default="", index=True)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)

    __table_args__ = (
        Index("ix_os_settlement_entry_item_time", "order_item_id", "observed_at", "id"),
    )


class OSAdCostFact(Base):
    """Canonical advertisement-spend evidence before item-level ledger attribution."""

    __tablename__ = "os_ad_cost_facts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    fact_key: Mapped[str] = mapped_column(String(200), index=True)
    platform: Mapped[str] = mapped_column(String(40), index=True)
    source_type: Mapped[str] = mapped_column(String(60), default="report", index=True)
    source_ref: Mapped[str] = mapped_column(String(240), index=True)
    external_order_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    external_item_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    external_product_id: Mapped[str] = mapped_column(String(220), default="", index=True)
    attribution_status: Mapped[str] = mapped_column(
        String(20), default="unattributed", index=True
    )
    ad_cost_krw: Mapped[int] = mapped_column(BigInteger, default=0)
    match_status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    matched_order_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_sales_order_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    matched_settlement_line_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_settlement_lines.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    raw_json: Mapped[str] = mapped_column(Text, default="{}")
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    matched_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "fact_key", name="uq_os_ad_cost_fact_tenant_key"),
        CheckConstraint("ad_cost_krw >= 0", name="ck_os_ad_cost_fact_nonnegative"),
        CheckConstraint(
            "attribution_status IN ('not_run','unattributed','attributed')",
            name="ck_os_ad_cost_fact_attribution_status",
        ),
        CheckConstraint(
            "(attribution_status != 'not_run') OR ad_cost_krw = 0",
            name="ck_os_ad_cost_fact_not_run_zero",
        ),
        CheckConstraint(
            "match_status IN ('pending','pending_settlement','matched','unmatched','ambiguous')",
            name="ck_os_ad_cost_fact_match_status",
        ),
        Index(
            "ix_os_ad_cost_fact_match_identity",
            "tenant_id",
            "platform",
            "external_order_id",
            "external_item_id",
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
    listing_id: Mapped[int | None] = mapped_column(ForeignKey("os_listings.id", ondelete="CASCADE"), nullable=True, index=True)
    signal_type: Mapped[str] = mapped_column(String(80), index=True)
    value_int: Mapped[int] = mapped_column(Integer, default=0)
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)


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
    correlation_id: Mapped[str] = mapped_column(String(160), default="", index=True)
    queue_name: Mapped[str] = mapped_column(String(40), default="default", index=True)
    dedupe_key: Mapped[str] = mapped_column(String(180), default="", index=True)
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    # queued | running | succeeded | failed | cancelled
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)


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
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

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
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
