"""Safe runtime maintenance and steady-state diagnostic for AutoSellerAI.

This command never retries dangerous tasks, never mutates marketplaces/suppliers,
and never deletes historical DB task records. With --apply-safe-recovery it only:
- migrates known legacy scheduler queue routing to canonical domain queues,
- removes FailedJobRegistry pointers whose underlying RQ job no longer exists,
- reconciles stale SAFE task journal rows against current RQ state.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from redis import Redis

from app.config import get_settings
from app.db import get_db
from app.os.commerce_automation_models import OSSchedulerRule
from app.os.runtime_health import get_runtime_health
from app.os.scheduler import ensure_default_scheduler_rules
from app.os.task_recovery import (
    prune_missing_failed_registry_entries,
    recover_stale_safe_tasks,
)


def _redis() -> Redis:
    return Redis.from_url(
        get_settings().redis_url,
        socket_connect_timeout=3,
        socket_timeout=5,
    )


def _scheduler_rules() -> list[dict[str, Any]]:
    with get_db() as db:
        rows = db.query(OSSchedulerRule).order_by(OSSchedulerRule.task_type).all()
        return [
            {
                "task_type": str(row.task_type or ""),
                "enabled": bool(row.enabled),
                "queue": str(row.queue_name or ""),
                "interval_minutes": int(row.interval_minutes or 0),
            }
            for row in rows
        ]


def run(*, apply_safe_recovery: bool = False) -> dict[str, Any]:
    maintenance: dict[str, Any] = {
        "applied": False,
        "scheduler_rules_migrated": False,
        "ghost_registry": {
            "checked": 0,
            "removed": 0,
            "removed_by_queue": {},
            "errors": {},
        },
        "task_recovery": {
            "checked": 0,
            "reconciled": 0,
            "orphaned": 0,
            "failed": 0,
        },
    }

    if apply_safe_recovery:
        before_rules = _scheduler_rules()
        before_map = {
            row["task_type"]: row["queue"]
            for row in before_rules
        }

        ensure_default_scheduler_rules()

        after_rules = _scheduler_rules()
        after_map = {
            row["task_type"]: row["queue"]
            for row in after_rules
        }
        maintenance["scheduler_rules_migrated"] = before_map != after_map

        redis = _redis()
        ghost = prune_missing_failed_registry_entries(redis)
        recovery = recover_stale_safe_tasks(redis)
        maintenance.update({
            "applied": True,
            "ghost_registry": ghost,
            "task_recovery": recovery,
        })

    rules = _scheduler_rules()
    legacy_sync_rules = [
        row["task_type"]
        for row in rules
        if row["enabled"] and row["queue"] == "sync"
    ]

    health = get_runtime_health()
    tasks = health.get("tasks") or {}
    rq = health.get("rq") or {}
    queues = rq.get("queues") or {}
    sync_queue = queues.get("sync") or {}

    stale_queued = int(tasks.get("stale_queued") or 0)
    stale_running = int(tasks.get("stale_running") or 0)
    sync_queued = int(sync_queue.get("queued") or 0)
    sync_started = int(sync_queue.get("started") or 0)

    operationally_stable = bool(
        health.get("ready")
        and not legacy_sync_rules
        and stale_queued == 0
        and stale_running == 0
        and sync_queued == 0
        and sync_started == 0
    )

    queue_summary = {
        name: {
            "status": str((state or {}).get("status") or ""),
            "queued": int((state or {}).get("queued") or 0),
            "started": int((state or {}).get("started") or 0),
            "failed_registry": int((state or {}).get("failed_registry") or 0),
            "workers": int((state or {}).get("workers") or 0),
        }
        for name, state in queues.items()
    }

    return {
        "ok": bool(health.get("ready")),
        "operationally_stable": operationally_stable,
        "runtime": {
            "ready": bool(health.get("ready")),
            "status": str(health.get("status") or ""),
            "database": str((health.get("database") or {}).get("status") or ""),
            "redis": str((health.get("redis") or {}).get("status") or ""),
            "worker_count": int(rq.get("worker_count") or 0),
            "tasks": {
                "active": int(tasks.get("active") or 0),
                "stale_queued": stale_queued,
                "stale_running": stale_running,
                "failed_24h": int(tasks.get("failed_24h") or 0),
                "orphaned_24h": int(tasks.get("orphaned_24h") or 0),
            },
            "queues": queue_summary,
        },
        "scheduler": {
            "legacy_sync_rules": legacy_sync_rules,
            "rules": rules,
        },
        "maintenance": maintenance,
        "historical_failures_preserved": True,
        "dangerous_tasks_retried": 0,
        "external_mutations_performed": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="AutoSellerAI safe runtime maintenance and steady-state diagnostic"
    )
    parser.add_argument(
        "--apply-safe-recovery",
        action="store_true",
        help=(
            "Apply only safe local recovery: scheduler queue migration, ghost RQ "
            "registry pruning, and stale SAFE task reconciliation."
        ),
    )
    args = parser.parse_args()

    result = run(apply_safe_recovery=bool(args.apply_safe_recovery))
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
