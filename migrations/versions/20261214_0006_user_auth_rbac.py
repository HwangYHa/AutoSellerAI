"""Commerce OS v4 user authentication and RBAC sessions

Revision ID: 20261214_0006
Revises: 20261211_0005
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261214_0006"
down_revision: Union[str, None] = "20261211_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("os_users") as batch:
        batch.add_column(sa.Column("password_hash", sa.String(255), nullable=False, server_default=""))
        batch.add_column(sa.Column("password_changed_at", sa.DateTime(), nullable=True))

    op.create_table(
        "os_user_sessions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("os_tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("os_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("token_hash", name="uq_os_user_sessions_token_hash"),
    )
    for name in ("tenant_id", "user_id", "token_hash", "expires_at", "revoked_at"):
        op.create_index(f"ix_os_user_sessions_{name}", "os_user_sessions", [name])
    op.create_index(
        "ix_os_user_session_active",
        "os_user_sessions",
        ["tenant_id", "user_id", "revoked_at", "expires_at"],
    )


def downgrade() -> None:
    op.drop_table("os_user_sessions")
    with op.batch_alter_table("os_users") as batch:
        batch.drop_column("password_changed_at")
        batch.drop_column("password_hash")
