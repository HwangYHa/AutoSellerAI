"""Live order-sync pipeline verifier with zero marketplace mutations.

This intentionally reads real Coupang/SmartStore orders and allows the normal
AutoSellerAI order_sync worker to persist/reconcile them locally. It never calls
publish/price/stock/tracking/supplier-purchase mutations and never prints order
values or PII.

Because this can create/update local order rows, explicit operator confirmation is
required. The verifier owns a short-lived maintenance lock so the recurring
scheduler cannot race the explicit order_sync lifecycle being verified.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from typing import Any
from uuid import uuid4

from redis import Redis

from app.config import get_settings
from app.db import PlatformOrder, get_db
from app.os.bridge import migrate_legacy_to_os
from app.os.models import OSSalesOrder, OSSalesOrderItem
from app.os.pii_protection import pii_protection_status
from app.os.scheduler import MAINTENANCE_RESET_KEY, ensure_default_scheduler_rules
from app.os.task_recovery import prune_missing_failed_registry_entries
from app.os.tasks import enqueue_task, get_task


TERMINAL = {"succeeded", "failed", "cancelled", "orphaned"}


def _redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=3,
        socket_timeout=5,
    )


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
    timeout = max(10, int(timeout_seconds))
    redis = _redis()
    pause_ttl = max(300, timeout + 120)
    pause_token = f"live-order-sync-e2e:{uuid4().hex}"
    pause_owned = False

    try:
        # Never overwrite a deployment/operator maintenance lock. The TTL is a
        # final safety net if this process dies before releasing its own token.
        pause_owned = bool(
            redis.set(
                MAINTENANCE_RESET_KEY,
                pause_token,
                nx=True,
                ex=pause_ttl,
            )
        )
        if not pause_owned:
            return {
                "ok": False,
                "phase": "maintenance-lock",
                "error": "다른 maintenance 작업이 진행 중이므로 order_sync E2E를 시작하지 않았습니다.",
                "marketplace_mutations_performed": 0,
                "local_db_writes": False,
                "pii_emitted": False,
            }

        # Apply the legacy sync -> domain queue migration immediately and remove
        # only broken RQ registry pointers whose job hashes no longer exist.
        ensure_default_scheduler_rules()
        registry_cleanup = prune_missing_failed_registry_entries(redis)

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
                "registry_cleanup": registry_cleanup,
                "marketplace_mutations_performed": 0,
                "local_db_writes": True,
                "pii_emitted": False,
            }

        task_id = int(receipt["task_id"])
        deadline = time.monotonic() + timeout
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
                "registry_cleanup": registry_cleanup,
                "marketplace_mutations_performed": 0,
                "local_db_writes": True,
                "pii_emitted": False,
            }

        after = _snapshot()
        pii = pii_protection_status()
        status = str(task.get("status") or "")
        queue_name = str(task.get("queue_name") or "")
        plaintext = int(pii.get("plaintext_values") or 0)

        replay: dict[str, Any] = {}
        after_replay = dict(after)
        idempotent = False
        if status == "succeeded":
            replay = migrate_legacy_to_os()
            after_replay = _snapshot()
            idempotent = (
                after_replay["canonical_orders"] == after["canonical_orders"]
                and after_replay["canonical_order_items"] == after["canonical_order_items"]
                and int(replay.get("new_orders") or 0) == 0
                and int(replay.get("new_order_items") or 0) == 0
            )

        ok = (
            status == "succeeded"
            and queue_name == "order.collect"
            and plaintext == 0
            and idempotent
        )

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
            "counts_after_bridge_replay": after_replay,
            "idempotency": {
                "ok": idempotent,
                "bridge_replay_new_orders": int(replay.get("new_orders") or 0),
                "bridge_replay_new_order_items": int(replay.get("new_order_items") or 0),
            },
            "registry_cleanup": registry_cleanup,
            "maintenance_lock": {
                "owned": pause_owned,
                "ttl_seconds": pause_ttl,
                "release_strategy": "owned-token-finally-with-ttl-fallback",
            },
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
    finally:
        if pause_owned:
            try:
                current = redis.get(MAINTENANCE_RESET_KEY)
                if isinstance(current, bytes):
                    current = current.decode("utf-8", errors="replace")
                if current == pause_token:
                    redis.delete(MAINTENANCE_RESET_KEY)
            except Exception:
                # TTL releases the lock even if Redis becomes temporarily
                # unavailable during verifier shutdown.
                pass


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
