"""Read-only PII protection status for canonical and legacy order data."""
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
PII_TABLES = ("os_sales_orders", "platform_orders")


def _empty_table_state() -> dict[str, Any]:
    return {
        "rows": 0,
        "plaintext_values": 0,
        "encrypted_values": 0,
        "empty_values": 0,
    }


def _scan_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    state = _empty_table_state()
    state["rows"] = len(rows)
    for row in rows:
        for name in PII_COLUMNS:
            value = str(row.get(name) or "")
            if not value:
                state["empty_values"] += 1
            elif value.startswith(PREFIX):
                state["encrypted_values"] += 1
            else:
                state["plaintext_values"] += 1
    return state


def pii_protection_status() -> dict[str, Any]:
    table_states: dict[str, dict[str, Any]] = {}
    with get_db() as db:
        available = set(inspect(db.get_bind()).get_table_names())
        for table_name in PII_TABLES:
            if table_name not in available:
                table_states[table_name] = _empty_table_state()
                continue
            rows = db.execute(
                text("SELECT " + ", ".join(PII_COLUMNS) + f" FROM {table_name}")
            ).mappings().all()
            table_states[table_name] = _scan_rows(list(rows))

    aggregate = _empty_table_state()
    for state in table_states.values():
        for key in aggregate:
            aggregate[key] += int(state.get(key) or 0)

    return {
        "key_configured": encryption_enabled(),
        **aggregate,
        "tables": table_states,
    }
