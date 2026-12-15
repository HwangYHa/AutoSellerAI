"""Encrypt existing canonical and legacy order PII in-place.

Safe sequence:
  1. Configure AUTOSELLER_DATA_ENCRYPTION_KEY (or *_FILE)
  2. alembic upgrade head
  3. python scripts/encrypt_order_pii.py --dry-run
  4. python scripts/encrypt_order_pii.py
  5. python scripts/encrypt_order_pii.py --verify

The script is idempotent. Values already prefixed enc:v1: are not re-encrypted.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from sqlalchemy import inspect, text

from app.db import get_db
from app.security.data_protection import (
    PREFIX,
    encryption_enabled,
    encrypt_text,
)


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
        "columns": {
            name: {"plaintext": 0, "encrypted": 0, "empty": 0}
            for name in PII_COLUMNS
        },
    }


def _scan_table(db, table_name: str) -> dict[str, Any]:
    state = _empty_table_state()
    rows = db.execute(
        text(
            "SELECT id, " + ", ".join(PII_COLUMNS) +
            f" FROM {table_name} ORDER BY id"
        )
    ).mappings().all()
    state["rows"] = len(rows)
    for row in rows:
        for name in PII_COLUMNS:
            value = str(row.get(name) or "")
            if not value:
                state["empty_values"] += 1
                state["columns"][name]["empty"] += 1
            elif value.startswith(PREFIX):
                state["encrypted_values"] += 1
                state["columns"][name]["encrypted"] += 1
            else:
                state["plaintext_values"] += 1
                state["columns"][name]["plaintext"] += 1
    return state


def scan() -> dict[str, Any]:
    tables: dict[str, dict[str, Any]] = {}
    with get_db() as db:
        available = set(inspect(db.get_bind()).get_table_names())
        for table_name in PII_TABLES:
            tables[table_name] = (
                _scan_table(db, table_name)
                if table_name in available
                else _empty_table_state()
            )

    result = {
        "rows": 0,
        "plaintext_values": 0,
        "encrypted_values": 0,
        "empty_values": 0,
        "tables": tables,
    }
    for state in tables.values():
        for key in ("rows", "plaintext_values", "encrypted_values", "empty_values"):
            result[key] += int(state.get(key) or 0)

    # Preserve the old top-level columns shape for callers that only handled the
    # canonical table before legacy order PII was brought under protection.
    result["columns"] = tables["os_sales_orders"]["columns"]
    return result


def migrate(*, dry_run: bool = False) -> dict[str, Any]:
    if not encryption_enabled():
        raise RuntimeError(
            "AUTOSELLER_DATA_ENCRYPTION_KEY가 필요합니다. "
            "scripts/generate_data_key.py로 키를 생성하세요."
        )

    before = scan()
    changed_rows = 0
    changed_values = 0
    changed_by_table: dict[str, int] = {name: 0 for name in PII_TABLES}

    if not dry_run:
        with get_db() as db:
            available = set(inspect(db.get_bind()).get_table_names())
            for table_name in PII_TABLES:
                if table_name not in available:
                    continue
                rows = db.execute(
                    text(
                        "SELECT id, " + ", ".join(PII_COLUMNS) +
                        f" FROM {table_name} ORDER BY id"
                    )
                ).mappings().all()
                for row in rows:
                    updates = {}
                    for name in PII_COLUMNS:
                        value = str(row.get(name) or "")
                        if value and not value.startswith(PREFIX):
                            updates[name] = encrypt_text(value)
                    if not updates:
                        continue
                    assignments = ", ".join(f"{name}=:{name}" for name in updates)
                    params = dict(updates)
                    params["row_id"] = int(row["id"])
                    db.execute(
                        text(f"UPDATE {table_name} SET {assignments} WHERE id=:row_id"),
                        params,
                    )
                    changed_rows += 1
                    changed_values += len(updates)
                    changed_by_table[table_name] += 1
            db.commit()

    after = scan()
    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "changed_rows": changed_rows,
        "changed_values": changed_values,
        "changed_by_table": changed_by_table,
        "before": before,
        "after": after,
    }


def verify() -> dict[str, Any]:
    if not encryption_enabled():
        raise RuntimeError("AUTOSELLER_DATA_ENCRYPTION_KEY가 필요합니다.")
    state = scan()
    ok = int(state["plaintext_values"]) == 0
    return {
        "ok": ok,
        "plaintext_values": int(state["plaintext_values"]),
        "encrypted_values": int(state["encrypted_values"]),
        "empty_values": int(state["empty_values"]),
        "rows": int(state["rows"]),
        "tables": state["tables"],
        "columns": state["columns"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Encrypt AutoSellerAI order PII")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    result = verify() if args.verify else migrate(dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
