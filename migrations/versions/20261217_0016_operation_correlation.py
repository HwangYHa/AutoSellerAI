"""End-to-end operation correlation journal

Revision ID: 20261217_0016
Revises: 20261217_0015
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0016"
down_revision: Union[str, None] = "20261217_0015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _add(table: str, index: str) -> None:
    with op.batch_alter_table(table) as batch:
        batch.add_column(
            sa.Column("correlation_id", sa.String(160), nullable=False, server_default="")
        )
        batch.create_index(index, ["correlation_id"])


def upgrade() -> None:
    _add("os_approval_requests", "ix_os_approval_requests_correlation_id")
    _add("os_operation_executions", "ix_os_operation_executions_correlation_id")
    _add("os_background_tasks", "ix_os_background_tasks_correlation_id")
    _add("os_outbox_events", "ix_os_outbox_events_correlation_id")

    op.execute(
        "UPDATE os_approval_requests "
        "SET correlation_id = 'approval:' || CAST(id AS VARCHAR) "
        "WHERE correlation_id = ''"
    )
    op.execute(
        "UPDATE os_operation_executions "
        "SET correlation_id = CASE "
        "WHEN approval_id IS NOT NULL THEN 'approval:' || CAST(approval_id AS VARCHAR) "
        "ELSE 'operation:' || id END "
        "WHERE correlation_id = ''"
    )
    op.execute(
        "UPDATE os_outbox_events "
        "SET correlation_id = CASE "
        "WHEN aggregate_type = 'approval' THEN 'approval:' || aggregate_id "
        "ELSE 'outbox:' || CAST(id AS VARCHAR) END "
        "WHERE correlation_id = ''"
    )
    op.execute(
        "UPDATE os_background_tasks "
        "SET correlation_id = 'task:' || CAST(id AS VARCHAR) "
        "WHERE correlation_id = ''"
    )


def downgrade() -> None:
    for table, index in (
        ("os_outbox_events", "ix_os_outbox_events_correlation_id"),
        ("os_background_tasks", "ix_os_background_tasks_correlation_id"),
        ("os_operation_executions", "ix_os_operation_executions_correlation_id"),
        ("os_approval_requests", "ix_os_approval_requests_correlation_id"),
    ):
        with op.batch_alter_table(table) as batch:
            batch.drop_index(index)
            batch.drop_column("correlation_id")
