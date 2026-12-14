"""Commercial SaaS foundation for AutoSellerAI Commerce OS.

These tables extend Seller OS v3 without replacing its proven product/order spine.
Phase 1 establishes tenant/account boundaries, durable outbox events and explicit
state-transition history while keeping existing single-operator code compatible
through the seeded default tenant (id=1).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.utcnow()


DEFAULT_TENANT_ID = 1
DEFAULT_TENANT_SLUG = "default"


class OSTenant(Base):
    __tablename__ = "os_tenants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    plan_code: Mapped[str] = mapped_column(String(50), default="owner", index=True)
    settings_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)


class OSUser(Base):
    __tablename__ = "os_users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    email: Mapped[str] = mapped_column(String(240))
    display_name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(30), default="owner", index=True)
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    password_hash: Mapped[str] = mapped_column(String(255), default="")
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_os_users_tenant_email"),
    )


class OSUserSession(Base):
    __tablename__ = "os_user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("os_users.id", ondelete="CASCADE"),
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)

    __table_args__ = (
        Index("ix_os_user_session_active", "tenant_id", "user_id", "revoked_at", "expires_at"),
    )


class OSMarketplaceAccount(Base):
    __tablename__ = "os_marketplace_accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(40), index=True)
    account_key: Mapped[str] = mapped_column(String(80), default="default", index=True)
    display_name: Mapped[str] = mapped_column(String(160), default="")
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    credentials_ref: Mapped[str] = mapped_column(String(240), default="")
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "platform", "account_key",
            name="uq_os_marketplace_account_identity",
        ),
        Index("ix_os_marketplace_account_status", "tenant_id", "platform", "status"),
    )


class OSSupplierAccount(Base):
    __tablename__ = "os_supplier_accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("os_suppliers.id", ondelete="CASCADE"),
        index=True,
    )
    account_key: Mapped[str] = mapped_column(String(80), default="default", index=True)
    display_name: Mapped[str] = mapped_column(String(160), default="")
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    credentials_ref: Mapped[str] = mapped_column(String(240), default="")
    capabilities_json: Mapped[str] = mapped_column(Text, default="[]")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "supplier_id", "account_key",
            name="uq_os_supplier_account_identity",
        ),
        Index("ix_os_supplier_account_status", "tenant_id", "supplier_id", "status"),
    )


class OSOutboxEvent(Base):
    __tablename__ = "os_outbox_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    event_key: Mapped[str] = mapped_column(String(180), unique=True, index=True)
    event_type: Mapped[str] = mapped_column(String(100), index=True)
    aggregate_type: Mapped[str] = mapped_column(String(80), index=True)
    aggregate_id: Mapped[str] = mapped_column(String(160), index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    # pending | processing | succeeded | retry | dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=12)
    available_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        Index(
            "ix_os_outbox_dispatch",
            "status", "available_at", "next_attempt_at", "id",
        ),
        Index(
            "ix_os_outbox_aggregate",
            "tenant_id", "aggregate_type", "aggregate_id", "id",
        ),
    )


class OSStateTransitionEvent(Base):
    __tablename__ = "os_state_transition_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[str] = mapped_column(String(160), index=True)
    from_state: Mapped[str] = mapped_column(String(60), default="", index=True)
    to_state: Mapped[str] = mapped_column(String(60), index=True)
    reason: Mapped[str] = mapped_column(String(500), default="")
    actor: Mapped[str] = mapped_column(String(120), default="system", index=True)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, index=True)

    __table_args__ = (
        Index(
            "ix_os_state_transition_entity",
            "tenant_id", "entity_type", "entity_id", "created_at",
        ),
    )


class OSTenantUsageDaily(Base):
    __tablename__ = "os_tenant_usage_daily"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    usage_date: Mapped[datetime.date] = mapped_column(Date, index=True)
    metric: Mapped[str] = mapped_column(String(80), index=True)
    used: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "usage_date", "metric",
            name="uq_os_tenant_usage_daily_metric",
        ),
        Index(
            "ix_os_tenant_usage_daily_lookup",
            "tenant_id", "usage_date", "metric",
        ),
    )


class OSFeatureFlag(Base):
    __tablename__ = "os_feature_flags"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    key: Mapped[str] = mapped_column(String(120), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "key", name="uq_os_feature_flags_tenant_key"),
    )
