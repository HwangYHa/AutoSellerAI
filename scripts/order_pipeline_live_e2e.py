"""LIVE order-pipeline E2E for personal production.

This verifier exercises the real safe order path:
Marketplace GET -> RQ order.collect -> legacy platform_orders -> canonical Commerce OS.

It performs zero marketplace mutations. It DOES write the normal collected-order
and canonical reconciliation records to the local PostgreSQL database, so explicit
operator confirmation is required. No buyer/receiver/order values or PII are
printed; only counts, queue names, task status and health metadata are emitted.
"""
from __future__ import annotations

import argparse
import json
import time
from typing import Any
from uuid import uuid4

from redis import Redis

from app.config import get_settings
from app.db import PlatformOrder, get_db
from app.os.bridge import migrate_legacy_to_os
from app.os.models import OSSalesOrder, OSSalesOrderItem
from app.os.runtime_health import get_runtime_health
from app.os.scheduler import MAINTENANCE_RESET_KEY, ensure_default_scheduler_rules
from app.os.task_recovery import prune_missing_failed_registry_entries
from app.os.tasks import enqueue_task, get_task


TERMINAL_STATUSES = {"succeeded", "failed", "orphaned", "cancelled", "canceled"}


def _redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=3,
        socket_timeout=5,
    )


def _counts(tenant_id: int) -> dict[str, int]:
    tid = int(tenant_id)
    with get_db() as db:
        legacy = db.query(PlatformOrder).count()
        canonical_orders = (
            db.query(OSSalesOrder)
            .filter(OSSalesOrder.tenant_id == tid)
            .count()
        )
        canonical_items = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(OSSalesOrder.tenant_id == tid)
            .count()
        )
    return {
        "legacy_platform_orders": int(legacy),
        "canonical_orders": int(canonical_orders),
        "canonical_order_items": int(canonical_items),
    }


def _sanitize_task(task: dict[str, Any] | None) -> dict[str, Any]:
    if not task:
        return {"status": "missing"}

    result = task.get("result") if isinstance(task.get("result"), dict) else {}
    orders = result.get("orders") if isinstance(result.get("orders"), dict) else {}
    bridge = result.get("bridge") if isinstance(result.get("bridge"), dict) else {}

    platform_counts: dict[str, Any] = {}
    for platform in ("coupang", "smartstore"):
        row = orders.get(platform) if isinstance(orders.get(platform), dict) else {}
        platform_counts[platform] = {
            "collected": int(row.get("collected") or 0),
            "new": int(row.get("new") or 0),
            "error_present": bool(row.get("error")),
        }

    return {
        "id": task.get("id"),
        "task_type": task.get("task_type"),
        "queue_name": task.get("queue_name"),
        "status": task.get("status"),
        "progress_pct": int(task.get("progress_pct") or 0),
        "marketplace_counts": platform_counts,
        "total_new": int(orders.get("total_new") or 0),
        "collection_error_count": len(orders.get("errors") or []),
        "bridge": {
            "new_orders": int(bridge.get("new_orders") or 0),
            "new_order_items": int(bridge.get("new_order_items") or 0),
            "new_settlements": int(bridge.get("new_settlements") or 0),
        },
        "error": str(task.get("error") or "")[:500],
    }


def run(
    *,
    tenant_id: int = 1,
    hours_back: int = 24,
    timeout_seconds: int = 300,
    poll_seconds: float = 2.0,
) -> dict[str, Any]:
    tid = max(1, int(tenant_id))
    hours = max(1, min(int(hours_back), 24))
    timeout = max(30, int(timeout_seconds))
    redis = _redis()
    pause_ttl = max(300, timeout + 120)
    pause_token = f"live-order-pipeline-e2e:{uuid4().hex}"
    pause_set = False

    try:
        # Prevent the recurring scheduler from racing this explicit verification.
        # Never overwrite another operator/deployment maintenance lock.
        pause_set = bool(
            redis.set(
                MAINTENANCE_RESET_KEY,
                pause_token,
                nx=True,
                ex=pause_ttl,
            )
        )
        if not pause_set:
            return {
                "ok": False,
                "mode": "live-order-pipeline",
                "phase": "maintenance-lock",
                "tenant_id": tid,
                "reason": "다른 maintenance 작업이 진행 중이므로 live order E2E를 시작하지 않았습니다.",
                "marketplace_mutations_performed": 0,
                "local_db_writes_performed": False,
                "privacy": {"pii_emitted": False, "order_values_emitted": False},
            }

        ensure_default_scheduler_rules()
        registry_cleanup = prune_missing_failed_registry_entries(redis)
        before = _counts(tid)

        enqueue = enqueue_task(
            "order_sync",
            {"hours": hours, "tenant_id": tid},
            queue_name="auto",
            dedupe_key=f"live-order-pipeline-e2e:{uuid4().hex}",
        )
        if not enqueue.get("ok"):
            return {
                "ok": False,
                "mode": "live-order-pipeline",
                "phase": "enqueue",
                "tenant_id": tid,
                "before": before,
                "enqueue": {
                    "ok": False,
                    "status": enqueue.get("status"),
                    "error": str(enqueue.get("error") or "")[:500],
                },
                "registry_cleanup": registry_cleanup,
                "marketplace_mutations_performed": 0,
                "local_db_writes_performed": True,
                "privacy": {"pii_emitted": False, "order_values_emitted": False},
            }

        task_id = int(enqueue["task_id"])
        deadline = time.monotonic() + timeout
        task: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            task = get_task(task_id)
            if task and str(task.get("status") or "").lower() in TERMINAL_STATUSES:
                break
            time.sleep(max(0.1, float(poll_seconds)))

        sanitized_task = _sanitize_task(task)
        status = str((task or {}).get("status") or "").lower()
        after_task = _counts(tid)

        bridge_replay: dict[str, Any] = {}
        after_replay = dict(after_task)
        idempotent = False
        if status == "succeeded":
            bridge_replay = migrate_legacy_to_os()
            after_replay = _counts(tid)
            idempotent = (
                after_replay["canonical_orders"] == after_task["canonical_orders"]
                and after_replay["canonical_order_items"] == after_task["canonical_order_items"]
                and int(bridge_replay.get("new_orders") or 0) == 0
                and int(bridge_replay.get("new_order_items") or 0) == 0
            )

        runtime = get_runtime_health()
        order_queue = ((runtime.get("rq") or {}).get("queues") or {}).get("order.collect") or {}
        routing_ok = sanitized_task.get("queue_name") == "order.collect"

        return {
            "ok": bool(status == "succeeded" and routing_ok and idempotent),
            "mode": "live-order-pipeline",
            "tenant_id": tid,
            "hours_back": hours,
            "task": sanitized_task,
            "routing": {
                "expected_queue": "order.collect",
                "actual_queue": sanitized_task.get("queue_name"),
                "ok": routing_ok,
            },
            "counts": {
                "before": before,
                "after_task": after_task,
                "after_bridge_replay": after_replay,
            },
            "idempotency": {
                "ok": idempotent,
                "bridge_replay_new_orders": int(bridge_replay.get("new_orders") or 0),
                "bridge_replay_new_order_items": int(bridge_replay.get("new_order_items") or 0),
            },
            "registry_cleanup": registry_cleanup,
            "runtime": {
                "ready": bool(runtime.get("ready")),
                "status": str(runtime.get("status") or ""),
                "order_collect": {
                    "status": order_queue.get("status"),
                    "queued": int(order_queue.get("queued") or 0),
                    "started": int(order_queue.get("started") or 0),
                    "failed_registry": int(order_queue.get("failed_registry") or 0),
                    "workers": int(order_queue.get("workers") or 0),
                },
            },
            "scheduler_pause": {
                "set": pause_set,
                "ttl_seconds": pause_ttl,
                "release_strategy": "owned-token-finally-with-ttl-fallback",
            },
            "marketplace_mutations_performed": 0,
            "local_db_writes_performed": True,
            "privacy": {
                "pii_emitted": False,
                "order_values_emitted": False,
            },
        }
    finally:
        if pause_set:
            try:
                current = redis.get(MAINTENANCE_RESET_KEY)
                if isinstance(current, bytes):
                    current = current.decode("utf-8", errors="replace")
                if current == pause_token:
                    redis.delete(MAINTENANCE_RESET_KEY)
            except Exception:
                # The TTL is the final safety net if Redis becomes unavailable
                # between acquisition and release.
                pass


def main() -> int:
    parser = argparse.ArgumentParser(
        description="LIVE marketplace-read -> RQ -> PostgreSQL order pipeline E2E"
    )
    parser.add_argument("--tenant-id", type=int, default=1)
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--timeout-seconds", type=int, default=300)
    parser.add_argument(
        "--confirm-live-order-sync",
        action="store_true",
        help=(
            "Required acknowledgement: real marketplace order GETs are performed and "
            "normal collected-order records are written to local PostgreSQL. "
            "No marketplace mutations are performed."
        ),
    )
    args = parser.parse_args()

    if not args.confirm_live_order_sync:
        print(
            json.dumps(
                {
                    "ok": False,
                    "refused": True,
                    "reason": (
                        "실판매 계정 주문을 읽고 로컬 PostgreSQL 주문수집/정합화 기록을 "
                        "생성하므로 --confirm-live-order-sync 확인이 필요합니다."
                    ),
                    "marketplace_mutations_performed": 0,
                    "local_db_writes_performed": False,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    result = run(
        tenant_id=args.tenant_id,
        hours_back=args.hours,
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
