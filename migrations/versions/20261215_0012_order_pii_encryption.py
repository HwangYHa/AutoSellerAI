"""Encrypt canonical sales-order PII at application layer

Revision ID: 20261215_0012
Revises: 20261215_0011
Create Date: 2026-12-15
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261215_0012"
down_revision: Union[str, None] = "20261215_0011"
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
    inspector = sa.inspect(op.get_bind())
    columns = {row["name"]: row for row in inspector.get_columns("os_sales_orders")}
    with op.batch_alter_table("os_sales_orders") as batch:
        for name in PII_COLUMNS:
            if name in columns:
                batch.alter_column(
                    name,
                    existing_type=columns[name]["type"],
                    type_=sa.Text(),
                    existing_nullable=bool(columns[name].get("nullable", False)),
                )


def downgrade() -> None:
    # Ciphertext can be longer than the legacy varchar widths. Downgrading the
    # physical type would risk truncation/data loss, so keep TEXT intentionally.
    pass
