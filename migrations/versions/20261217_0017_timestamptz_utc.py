"""Convert canonical OS timestamps to PostgreSQL TIMESTAMPTZ

Revision ID: 20261217_0017_timestamptz_utc
Revises: 20261217_0016
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0017_timestamptz_utc"
down_revision: Union[str, None] = "20261217_0016"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamp_columns(bind):
    inspector = sa.inspect(bind)
    for table_name in sorted(inspector.get_table_names()):
        if not table_name.startswith("os_"):
            continue
        for column in inspector.get_columns(table_name):
            column_type = column.get("type")
            if isinstance(column_type, sa.DateTime):
                yield table_name, str(column["name"]), column_type


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    preparer = bind.dialect.identifier_preparer
    for table_name, column_name, column_type in list(_timestamp_columns(bind)):
        if bool(getattr(column_type, "timezone", False)):
            continue
        qcolumn = preparer.quote(column_name)
        op.alter_column(
            table_name,
            column_name,
            existing_type=column_type,
            type_=sa.DateTime(timezone=True),
            postgresql_using=f"{qcolumn} AT TIME ZONE 'UTC'",
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    preparer = bind.dialect.identifier_preparer
    for table_name, column_name, column_type in list(_timestamp_columns(bind)):
        if not bool(getattr(column_type, "timezone", False)):
            continue
        qcolumn = preparer.quote(column_name)
        op.alter_column(
            table_name,
            column_name,
            existing_type=column_type,
            type_=sa.DateTime(timezone=False),
            postgresql_using=f"{qcolumn} AT TIME ZONE 'UTC'",
        )
