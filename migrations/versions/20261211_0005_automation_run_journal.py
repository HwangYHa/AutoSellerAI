"""Commerce OS v4 Workflow execution journal

Revision ID: 20261211_0005
Revises: 20261211_0004
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261211_0005"
down_revision: Union[str, None] = "20261211_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "os_automation_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False, server_default=sa.text("1")),
        sa.Column("rule_id", sa.Integer(), sa.ForeignKey("os_automation_rules.id", ondelete="SET NULL"), nullable=True),
        sa.Column("rule_name", sa.String(180), nullable=False),
        sa.Column("event_type", sa.String(120), nullable=False),
        sa.Column("source_event_id", sa.String(160), nullable=False),
        sa.Column("facts_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("action_count", sa.Integer(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    for name in ("tenant_id", "rule_id", "event_type", "source_event_id", "status", "started_at"):
        op.create_index(f"ix_os_automation_runs_{name}", "os_automation_runs", [name])
    op.create_index(
        "ix_os_automation_run_work",
        "os_automation_runs",
        ["tenant_id", "status", "event_type", "started_at"],
    )


def downgrade() -> None:
    op.drop_table("os_automation_runs")
