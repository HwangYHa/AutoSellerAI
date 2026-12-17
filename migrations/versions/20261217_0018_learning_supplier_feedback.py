"""Supplier-aware confirmed learning signals

Revision ID: 20261217_0018_learning_supplier_feedback
Revises: 20261217_0017_timestamptz_utc
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0018_learning_supplier_feedback"
down_revision: Union[str, None] = "20261217_0017_timestamptz_utc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Alembic's historical PostgreSQL version table was created as VARCHAR(32).
    # New descriptive revision IDs exceed that width. Widen it before Alembic
    # records this revision; SQLite does not enforce VARCHAR length.
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.alter_column(
            "alembic_version",
            "version_num",
            existing_type=sa.String(32),
            type_=sa.String(128),
            existing_nullable=False,
        )

    with op.batch_alter_table("os_learning_signals") as batch:
        batch.add_column(sa.Column("supplier_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("supplier_offer_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("signal_key", sa.String(220), nullable=True))
        batch.create_foreign_key(
            "fk_os_learning_signal_supplier",
            "os_suppliers",
            ["supplier_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_foreign_key(
            "fk_os_learning_signal_supplier_offer",
            "os_supplier_offers",
            ["supplier_offer_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_index("ix_os_learning_signals_supplier_id", ["supplier_id"])
        batch.create_index("ix_os_learning_signals_supplier_offer_id", ["supplier_offer_id"])
        batch.create_index("ix_os_learning_signals_signal_key", ["signal_key"], unique=True)
        batch.alter_column(
            "value_int",
            existing_type=sa.Integer(),
            type_=sa.BigInteger(),
            existing_nullable=False,
        )

    op.execute(
        "UPDATE os_learning_signals "
        "SET signal_key = 'legacy-' || CAST(id AS VARCHAR) "
        "WHERE signal_key IS NULL OR signal_key = ''"
    )

    with op.batch_alter_table("os_learning_signals") as batch:
        batch.alter_column(
            "signal_key",
            existing_type=sa.String(220),
            nullable=False,
        )


def downgrade() -> None:
    # Keep alembic_version widened. Shrinking it here would fail while the
    # current revision identifier itself is longer than 32 characters.
    with op.batch_alter_table("os_learning_signals") as batch:
        batch.alter_column(
            "value_int",
            existing_type=sa.BigInteger(),
            type_=sa.Integer(),
            existing_nullable=False,
        )
        batch.drop_index("ix_os_learning_signals_signal_key")
        batch.drop_index("ix_os_learning_signals_supplier_offer_id")
        batch.drop_index("ix_os_learning_signals_supplier_id")
        batch.drop_constraint("fk_os_learning_signal_supplier_offer", type_="foreignkey")
        batch.drop_constraint("fk_os_learning_signal_supplier", type_="foreignkey")
        batch.drop_column("signal_key")
        batch.drop_column("supplier_offer_id")
        batch.drop_column("supplier_id")
