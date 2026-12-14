"""Operations Agent multi-turn conversation journal

Revision ID: 20261214_0009
Revises: 20261214_0008
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_0009"
down_revision: Union[str, None] = "20261214_0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_agent_conversations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default="1"),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("os_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("conversation_key", sa.String(64), nullable=False),
        sa.Column("title", sa.String(180), nullable=False, server_default=""),
        sa.Column("status", sa.String(30), nullable=False, server_default="active"),
        sa.Column("last_intent", sa.String(80), nullable=False, server_default=""),
        sa.Column("planner_provider", sa.String(40), nullable=False, server_default="deterministic"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "tenant_id", "conversation_key",
            name="uq_os_agent_conversation_tenant_key",
        ),
    )
    for name, cols in (
        ("ix_os_agent_conversations_tenant_id", ["tenant_id"]),
        ("ix_os_agent_conversations_user_id", ["user_id"]),
        ("ix_os_agent_conversations_conversation_key", ["conversation_key"]),
        ("ix_os_agent_conversations_status", ["status"]),
        ("ix_os_agent_conversations_last_intent", ["last_intent"]),
        ("ix_os_agent_conversations_created_at", ["created_at"]),
        ("ix_os_agent_conversation_user_work", ["tenant_id", "user_id", "status", "updated_at"]),
    ):
        op.create_index(name, "os_agent_conversations", cols)

    op.create_table(
        "os_agent_messages",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default="1"),
        sa.Column("conversation_id", sa.Integer(), sa.ForeignKey("os_agent_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("intent", sa.String(80), nullable=False, server_default=""),
        sa.Column("planner_provider", sa.String(40), nullable=False, server_default=""),
        sa.Column("result_summary_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for name, cols in (
        ("ix_os_agent_messages_tenant_id", ["tenant_id"]),
        ("ix_os_agent_messages_conversation_id", ["conversation_id"]),
        ("ix_os_agent_messages_role", ["role"]),
        ("ix_os_agent_messages_intent", ["intent"]),
        ("ix_os_agent_messages_created_at", ["created_at"]),
        ("ix_os_agent_message_history", ["tenant_id", "conversation_id", "created_at", "id"]),
    ):
        op.create_index(name, "os_agent_messages", cols)


def downgrade() -> None:
    op.drop_table("os_agent_messages")
    op.drop_table("os_agent_conversations")
