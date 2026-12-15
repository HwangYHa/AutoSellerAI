"""Read-only PII protection status for canonical order data."""
from __future__ import annotations

from typing import Any

from sqlalchemy import inspect, text

from app.db import get_db
from app.security.data_protection import PREFIX, encryption_enabled


PII_COLUMNS = (
    "buyer_name",
    "receiver_name",
    "receiver_phone",
    "shipping_address",
    "shipping_message",
)


def pii_protection_status() -> dict[str, Any]:
    with get_db() as db:
        bind = db.get_bind()
        if "os_sales_orders" not in set(inspect(bind).get_table_names()):
            return {
                "key_configured": encryption_enabled(),
                "rows": 0,
                "plaintext_values": 0,
                "encrypted_values": 0,
                "empty_values": 0,
            }

        rows = db.execute(
            text("SELECT " + ", ".join(PII_COLUMNS) + " FROM os_sales_orders")
        ).mappings().all()

    plaintext = 0
    encrypted = 0
    empty = 0
    for row in rows:
        for name in PII_COLUMNS:
            value = str(row.get(name) or "")
            if not value:
                empty += 1
            elif value.startswith(PREFIX):
                encrypted += 1
            else:
                plaintext += 1

    return {
        "key_configured": encryption_enabled(),
        "rows": len(rows),
        "plaintext_values": plaintext,
        "encrypted_values": encrypted,
        "empty_values": empty,
    }
