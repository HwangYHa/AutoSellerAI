"""Commerce OS v4 automation and AI operations

Revision ID: 20261211_0004
Revises: 20261210_0003
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261211_0004"
down_revision: Union[str, None] = "20261210_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_automation_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("trigger_type", sa.String(120), nullable=False),
        sa.Column("conditions_json", sa.Text(), nullable=False),
        sa.Column("actions_json", sa.Text(), nullable=False),
        sa.Column("risk_mode", sa.String(30), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("trigger_count", sa.Integer(), nullable=False),
        sa.Column("last_triggered_at", sa.DateTime(), nullable=True),
        sa.Column("last_result_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "name", name="uq_os_automation_rule_tenant_name"),
    )
    for name in ("tenant_id", "trigger_type", "risk_mode", "enabled", "priority"):
        op.create_index(f"ix_os_automation_rules_{name}", "os_automation_rules", [name])
    op.create_index(
        "ix_os_automation_rule_dispatch",
        "os_automation_rules",
        ["tenant_id", "enabled", "trigger_type", "priority"],
    )

    op.create_table(
        "os_ai_action_proposals",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("proposal_key", sa.String(200), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("action_type", sa.String(120), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "proposal_key", name="uq_os_ai_action_proposal_tenant_key"),
    )
    for name in ("tenant_id", "source", "action_type", "risk_level", "status", "created_at"):
        op.create_index(f"ix_os_ai_action_proposals_{name}", "os_ai_action_proposals", [name])
    op.create_index(
        "ix_os_ai_action_proposal_work",
        "os_ai_action_proposals",
        ["tenant_id", "status", "risk_level", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("os_ai_action_proposals")
    op.drop_table("os_automation_rules")
