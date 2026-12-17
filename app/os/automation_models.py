"""Commerce OS v4 automation and AI operations models."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime
from app.os.saas_models import DEFAULT_TENANT_ID


def _utcnow() -> datetime:
    return datetime.utcnow()


class OSAutomationRule(Base):
    __tablename__ = "os_automation_rules"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(String(500), default="")
    trigger_type: Mapped[str] = mapped_column(String(120), index=True)
    conditions_json: Mapped[str] = mapped_column(Text, default="[]")
    actions_json: Mapped[str] = mapped_column(Text, default="[]")
    risk_mode: Mapped[str] = mapped_column(String(30), default="approval", index=True)
    # suggest | approval | auto_safe
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=100, index=True)
    trigger_count: Mapped[int] = mapped_column(Integer, default=0)
    last_triggered_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    last_result_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_os_automation_rule_tenant_name"),
        Index(
            "ix_os_automation_rule_dispatch",
            "tenant_id", "enabled", "trigger_type", "priority",
        ),
    )


class OSAIActionProposal(Base):
    __tablename__ = "os_ai_action_proposals"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    proposal_key: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(80), default="operations", index=True)
    title: Mapped[str] = mapped_column(String(240))
    summary: Mapped[str] = mapped_column(Text, default="")
    action_type: Mapped[str] = mapped_column(String(120), default="", index=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    risk_level: Mapped[str] = mapped_column(String(30), default="medium", index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # draft | approval_required | approved | executed | dismissed | expired
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "proposal_key",
            name="uq_os_ai_action_proposal_tenant_key",
        ),
        Index(
            "ix_os_ai_action_proposal_work",
            "tenant_id", "status", "risk_level", "created_at",
        ),
    )



class OSAutomationRun(Base):
    """Immutable-ish execution journal for one matched Workflow rule."""

    __tablename__ = "os_automation_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    rule_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_automation_rules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    rule_name: Mapped[str] = mapped_column(String(180), default="")
    event_type: Mapped[str] = mapped_column(String(120), index=True)
    source_event_id: Mapped[str] = mapped_column(String(160), default="", index=True)
    facts_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="running", index=True)
    action_count: Mapped[int] = mapped_column(Integer, default=0)
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow)

    __table_args__ = (
        Index(
            "ix_os_automation_run_work",
            "tenant_id", "status", "event_type", "started_at",
        ),
    )



class OSAgentConversation(Base):
    """Tenant/user scoped multi-turn Operations Agent conversation."""

    __tablename__ = "os_agent_conversations"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("os_users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    conversation_key: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(180), default="")
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    # active | archived
    last_intent: Mapped[str] = mapped_column(String(80), default="", index=True)
    planner_provider: Mapped[str] = mapped_column(String(40), default="deterministic")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "conversation_key",
            name="uq_os_agent_conversation_tenant_key",
        ),
        Index(
            "ix_os_agent_conversation_user_work",
            "tenant_id", "user_id", "status", "updated_at",
        ),
    )


class OSAgentMessage(Base):
    """Minimal persisted conversation turn.

    Full operation result rows are deliberately not stored here. result_summary_json
    contains only counts, proposal IDs and grounding labels needed for continuity.
    """

    __tablename__ = "os_agent_messages"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("os_tenants.id", ondelete="CASCADE"),
        default=DEFAULT_TENANT_ID,
        server_default=str(DEFAULT_TENANT_ID),
        index=True,
    )
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("os_agent_conversations.id", ondelete="CASCADE"),
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), index=True)
    # user | assistant
    content: Mapped[str] = mapped_column(Text, default="")
    intent: Mapped[str] = mapped_column(String(80), default="", index=True)
    planner_provider: Mapped[str] = mapped_column(String(40), default="")
    result_summary_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_utcnow, index=True)

    __table_args__ = (
        Index(
            "ix_os_agent_message_history",
            "tenant_id", "conversation_id", "created_at", "id",
        ),
    )
