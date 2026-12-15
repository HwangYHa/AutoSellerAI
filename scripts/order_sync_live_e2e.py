"""Live order-sync pipeline verifier with zero marketplace mutations.

This intentionally reads real Coupang/SmartStore orders and allows the normal
AutoSellerAI order_sync worker to persist/reconcile them locally. It never calls
publish/price/stock/tracking/supplier-purchase mutations and never prints order
values or PII.

Because this can create/update local order rows, explicit operator confirmation is
required.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from typing import Any

from app.db import PlatformOrder, get_db
from app.os.models import OSSalesOrder, OSSalesOrderItem
from app.os.pii_protection import pii_protection_status
from app.os.tasks import enqueue_task, get_task


TERMINAL = {"succeeded", "failed", "cancelled", "orphaned"}


def _snapshot() -> dict[str, int]:
    with get_db() as db:
        return {
            "platform_orders": db.query(PlatformOrder).count(),
            "platform_orders_unlinked": db.query(PlatformOrder).filter(
                PlatformOrder.product_id.is_(None)
            ).count(),
            "canonical_orders": db.query(OSSalesOrder).count(),
            "canonical_order_items": db.query(OSSalesOrderItem).count(),
            "canonical_items_unlinked": db.query(OSSalesOrderItem).filter(
                OSSalesOrderItem.product_id.is_(None)
            ).count(),
        }


def _delta(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    return {
        key: int(after.get(key, 0)) - int(before.get(key, 0))
        for key in sorted(set(before) | set(after))
    }


def run(*, hours: int = 24, timeout_seconds: int = 180) -> dict[str, Any]:
    before = _snapshot()
    dedupe = f"live-order-sync-e2e:{datetime.utcnow().strftime('%Y%m%dT%H%M%S%f')}"
    receipt = enqueue_task(
        "order_sync",
        {"hours": max(1, min(int(hours), 24))},
        queue_name="auto",
        dedupe_key=dedupe,
    )
    if not receipt.get("ok"):
        return {
            "ok": False,
            "phase": "enqueue",
            "error": str(receipt.get("error") or "order_sync enqueue failed")[:500],
            "marketplace_mutations_performed": 0,
            "local_db_writes": True,
            "pii_emitted": False,
        }

    task_id = int(receipt["task_id"])
    deadline = time.monotonic() + max(10, int(timeout_seconds))
    task: dict[str, Any] | None = None

    while time.monotonic() < deadline:
        task = get_task(task_id)
        if task and str(task.get("status") or "") in TERMINAL:
            break
        time.sleep(1)

    if not task or str(task.get("status") or "") not in TERMINAL:
        return {
            "ok": False,
            "phase": "wait",
            "task_id": task_id,
            "status": str((task or {}).get("status") or "unknown"),
            "queue": str((task or {}).get("queue_name") or ""),
            "error": "order_sync did not reach a terminal state before timeout",
            "marketplace_mutations_performed": 0,
            "local_db_writes": True,
            "pii_emitted": False,
        }

    after = _snapshot()
    pii = pii_protection_status()
    status = str(task.get("status") or "")
    queue_name = str(task.get("queue_name") or "")
    plaintext = int(pii.get("plaintext_values") or 0)
    ok = status == "succeeded" and queue_name == "order.collect" and plaintext == 0

    return {
        "ok": ok,
        "mode": "live-readonly-marketplace/local-write",
        "task_id": task_id,
        "task_status": status,
        "queue": queue_name,
        "progress_pct": int(task.get("progress_pct") or 0),
        "error": "" if status == "succeeded" else str(task.get("error") or "")[:500],
        "counts_before": before,
        "counts_after": after,
        "count_delta": _delta(before, after),
        "pii": {
            "key_configured": bool(pii.get("key_configured")),
            "plaintext_values": plaintext,
            "encrypted_values": int(pii.get("encrypted_values") or 0),
            "tables": {
                name: {
                    "rows": int(state.get("rows") or 0),
                    "plaintext_values": int(state.get("plaintext_values") or 0),
                    "encrypted_values": int(state.get("encrypted_values") or 0),
                }
                for name, state in (pii.get("tables") or {}).items()
            },
        },
        "marketplace_mutations_performed": 0,
        "local_db_writes": True,
        "pii_emitted": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="LIVE order_sync verifier: marketplace reads + local DB reconciliation only"
    )
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--timeout-seconds", type=int, default=180)
    parser.add_argument(
        "--confirm-live-readonly-local-write",
        action="store_true",
        help=(
            "Required acknowledgement: reads real seller accounts and may create/update "
            "local order/canonical rows, but performs zero marketplace mutations."
        ),
    )
    args = parser.parse_args()

    if not args.confirm_live_readonly_local_write:
        result = {
            "ok": False,
            "refused": True,
            "reason": (
                "실판매 계정 조회와 로컬 주문 DB 쓰기가 포함되므로 "
                "--confirm-live-readonly-local-write 확인이 필요합니다."
            ),
            "marketplace_mutations_performed": 0,
            "local_db_writes": False,
            "pii_emitted": False,
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    result = run(hours=args.hours, timeout_seconds=args.timeout_seconds)
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
