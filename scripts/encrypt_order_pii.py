"""Encrypt existing plaintext order PII in-place after schema upgrade.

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

from sqlalchemy import text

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


def scan() -> dict:
    result = {
        "rows": 0,
        "plaintext_values": 0,
        "encrypted_values": 0,
        "empty_values": 0,
        "columns": {name: {"plaintext": 0, "encrypted": 0, "empty": 0} for name in PII_COLUMNS},
    }
    with get_db() as db:
        rows = db.execute(
            text(
                "SELECT id, " + ", ".join(PII_COLUMNS) +
                " FROM os_sales_orders ORDER BY id"
            )
        ).mappings().all()
        result["rows"] = len(rows)
        for row in rows:
            for name in PII_COLUMNS:
                value = str(row.get(name) or "")
                if not value:
                    result["empty_values"] += 1
                    result["columns"][name]["empty"] += 1
                elif value.startswith(PREFIX):
                    result["encrypted_values"] += 1
                    result["columns"][name]["encrypted"] += 1
                else:
                    result["plaintext_values"] += 1
                    result["columns"][name]["plaintext"] += 1
    return result


def migrate(*, dry_run: bool = False) -> dict:
    if not encryption_enabled():
        raise RuntimeError(
            "AUTOSELLER_DATA_ENCRYPTION_KEY가 필요합니다. "
            "scripts/generate_data_key.py로 키를 생성하세요."
        )

    before = scan()
    changed_rows = 0
    changed_values = 0

    if not dry_run:
        with get_db() as db:
            rows = db.execute(
                text(
                    "SELECT id, " + ", ".join(PII_COLUMNS) +
                    " FROM os_sales_orders ORDER BY id"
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
                updates["row_id"] = int(row["id"])
                db.execute(
                    text(f"UPDATE os_sales_orders SET {assignments} WHERE id=:row_id"),
                    updates,
                )
                changed_rows += 1
                changed_values += len(updates) - 1
            db.commit()

    after = scan()
    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "changed_rows": changed_rows,
        "changed_values": changed_values,
        "before": before,
        "after": after,
    }


def verify() -> dict:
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
        "columns": state["columns"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Encrypt AutoSellerAI canonical order PII")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    result = verify() if args.verify else migrate(dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
