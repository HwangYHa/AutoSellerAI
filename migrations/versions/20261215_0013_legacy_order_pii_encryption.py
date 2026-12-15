"""Encrypt legacy platform-order PII at application layer

Revision ID: 20261215_0013
Revises: 20261215_0012
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261215_0013"
down_revision: Union[str, None] = "20261215_0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PII_COLUMNS = (
    "buyer_name",
    "receiver_name",
    "receiver_phone",
    "shipping_address",
    "shipping_message",
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "platform_orders" not in set(inspector.get_table_names()):
        return

    columns = {row["name"]: row for row in inspector.get_columns("platform_orders")}
    with op.batch_alter_table("platform_orders") as batch:
        for name in PII_COLUMNS:
            if name in columns:
                batch.alter_column(
                    name,
                    existing_type=columns[name]["type"],
                    type_=sa.Text(),
                    existing_nullable=bool(columns[name].get("nullable", False)),
                )


def downgrade() -> None:
    # AES-GCM ciphertext can exceed the old varchar limits. Keep TEXT to avoid
    # truncation/data loss even if the schema revision is rolled back.
    pass
