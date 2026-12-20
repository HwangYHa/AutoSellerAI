"""Seller OS recurring scheduler with GUI-configurable database rules."""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime

from redis import Redis

from app.config import get_settings
from app.db import get_db
from app.os.commerce_automation_models import OSSchedulerRule
from app.os.connections import configured_order_channels
from app.os.schema import ensure_os_schema
from app.os.task_recovery import prune_missing_failed_registry_entries, recover_stale_safe_tasks
from app.os.tasks import enqueue_task

logger = logging.getLogger(__name__)
MAINTENANCE_RESET_KEY = "seller-os:maintenance:reset"

DEFAULT_JOBS = {
    "order_sync": {"default_minutes": 1, "payload": {"hours": 24}, "queue": "order.collect", "description": "쿠팡·스마트스토어 주문 동기화"},
    "claim_sync": {"default_minutes": 1, "payload": {"hours": 24}, "queue": "marketplace.sync", "description": "취소·반품·교환 변경분 수집"},
    "payment_sync": {"default_minutes": 1, "payload": {"limit": 100}, "queue": "procurement", "description": "카드앱/API 결제상태 확인"},
    "fulfillment_cycle": {"default_minutes": 1, "payload": {}, "queue": "fulfillment", "description": "발주·송장 자동화 사이클"},
    "inquiry_sync": {"default_minutes": 5, "payload": {}, "queue": "marketplace.sync", "description": "상품/구매자 문의 수집"},
    "inventory_automation": {"default_minutes": 5, "payload": {"confirmations": 2}, "queue": "inventory", "description": "안전재고 품절·재입고 감시"},
    "settlement_sync": {"default_minutes": 60, "payload": {"days": 7}, "queue": "settlement", "description": "판매채널 정산 내역 수집"},
    "catalog_sync": {"default_minutes": 60, "payload": {}, "queue": "marketplace.sync", "description": "판매상품 동기화"},
    "supplier_auto_match": {
        "default_minutes": 180,
        "payload": {"tenant_id": 1, "limit": 10, "start_after": None,
                    "dry_run": False, "source": "auto", "candidates_per_supplier": 5},
        "queue": "procurement",
        "description": "공급처 미연결 상품 검증 탐색 및 정확 일치 자동 연결",
        "enabled": False,
    },
    "supplier_offer_sync": {
        "default_minutes": 360,
        "payload": {
            "tenant_id": 1,
            "limit": 100,
            "create_failover_proposals": True,
        },
        "queue": "procurement",
        "description": "연결 공급처 실데이터 갱신 → 검증 Failover 제안",
        "enabled": False,
    },
    "data_reconcile": {"default_minutes": 30, "payload": {"remote": False}, "queue": "marketplace.sync", "description": "데이터 관계 정합성 복구"},
    "pricing_watch": {"default_minutes": 360, "payload": {"max_supplier_items": 500, "live": True}, "queue": "pricing", "description": "도매가·마진 위험 감시 → 승인대기열 + 알림", "enabled": False},
}

# Backward-compatible public name used by existing tests and integrations. Runtime
# scheduling is DB-driven; this map is only the immutable seed/default contract.
SAFE_JOBS = DEFAULT_JOBS


def _enabled() -> bool:
    return str(os.getenv("SELLER_SCHEDULER_ENABLED", "true")).strip().lower() in {"1", "true", "yes", "on", "y"}


def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_connect_timeout=3, socket_timeout=5)


def _bucket(interval_minutes: int, now: float | None = None) -> int:
    return int((now or time.time()) // (max(1, interval_minutes) * 60))


def ensure_default_scheduler_rules() -> None:
    """Seed defaults and migrate legacy scheduler queue routing safely.

    Older installations stored every recurring task on the generic sync queue.
    Once domain queues were introduced those persisted rows stayed authoritative,
    so upgraded databases kept routing order/claim/catalog work through sync.
    Only the known legacy queue value is rewritten; custom queue names, intervals,
    enabled flags, payloads and descriptions remain user-controlled.
    """
    ensure_os_schema()
    with get_db() as db:
        rows = db.query(OSSchedulerRule).all()
        existing = {x.task_type: x for x in rows}
        changed = False
        for task_type, spec in DEFAULT_JOBS.items():
            row = existing.get(task_type)
            if row is None:
                db.add(OSSchedulerRule(
                    task_type=task_type,
                    enabled=bool(spec.get("enabled", True)),
                    interval_minutes=int(spec["default_minutes"]),
                    queue_name=str(spec["queue"]),
                    payload_json=json.dumps(spec["payload"], ensure_ascii=False),
                    description=str(spec["description"]),
                ))
                changed = True
                continue

            canonical_queue = str(spec["queue"])
            if str(row.queue_name or "").strip() == "sync" and canonical_queue != "sync":
                logger.warning(
                    "migrating legacy scheduler queue task_type=%s sync -> %s",
                    task_type,
                    canonical_queue,
                )
                row.queue_name = canonical_queue
                changed = True

        if changed:
            db.commit()

def _job_rules() -> list[dict]:
    ensure_default_scheduler_rules()
    with get_db() as db:
        rows = db.query(OSSchedulerRule).order_by(OSSchedulerRule.task_type).all()
        result = []
        for row in rows:
            try:
                payload = json.loads(row.payload_json or "{}")
                if not isinstance(payload, dict):
                    payload = {}
            except Exception:
                payload = {}
            result.append({
                "id": row.id,
                "task_type": row.task_type,
                "enabled": bool(row.enabled),
                "interval_minutes": max(1, int(row.interval_minutes or 1)),
                "queue": row.queue_name or "sync",
                "payload": payload,
            })
        return result


def schedule_due_jobs(redis: Redis | None = None, *, now: float | None = None) -> list[dict]:
    if not _enabled():
        return []
    redis = redis or _redis()
    if redis.exists(MAINTENANCE_RESET_KEY):
        return []
    timestamp = now or time.time()
    results: list[dict] = []
    for spec in _job_rules():
        if not spec["enabled"]:
            continue
        task_type = spec["task_type"]
        payload = dict(spec["payload"])
        if task_type == "order_sync":
            channels = configured_order_channels()
            if not channels:
                continue
            payload.update(source="auto", channels=channels)
        if task_type == "supplier_offer_sync":
            # Persisted scheduler rules may predate the automatic cursor field.
            payload["source"] = "auto"
        interval = spec["interval_minutes"]
        bucket = _bucket(interval, timestamp)
        marker = f"seller-os:schedule:{task_type}:{bucket}"
        claimed = redis.set(marker, "1", nx=True, ex=max(120, interval * 60 * 2))
        if not claimed:
            continue
        result = enqueue_task(
            task_type,
            payload,
            queue_name=str(spec["queue"]),
            dedupe_key=f"scheduled:{task_type}",
        )
        if result.get("ok") and not result.get("reused"):
            with get_db() as db:
                row = db.query(OSSchedulerRule).filter_by(id=int(spec["id"])).first()
                if row:
                    row.last_enqueued_at = datetime.utcnow()
                    db.commit()
        results.append({"task_type": task_type, "interval_minutes": interval, **result})
    return results


def run_forever() -> None:
    logging.basicConfig(level=getattr(logging, str(get_settings().log_level).upper(), logging.INFO))
    logger.info("Seller OS scheduler started")
    next_recovery_at = 0.0
    while True:
        try:
            redis = _redis()
            if redis.exists(MAINTENANCE_RESET_KEY):
                logger.warning("Seller OS maintenance reset lock active; scheduling paused")
                time.sleep(30)
                continue
            now_mono = time.monotonic()
            if now_mono >= next_recovery_at:
                registry_cleanup = prune_missing_failed_registry_entries(redis)
                if registry_cleanup.get("removed"):
                    logger.warning(
                        "pruned missing FailedJobRegistry entries count=%s queues=%s",
                        registry_cleanup.get("removed"),
                        sorted((registry_cleanup.get("removed_by_queue") or {}).keys()),
                    )
                if registry_cleanup.get("errors"):
                    logger.warning("FailedJobRegistry cleanup errors=%s", registry_cleanup.get("errors"))

                recovery = recover_stale_safe_tasks(redis)
                if recovery.get("reconciled"):
                    logger.info("reconciled completed RQ jobs count=%s ids=%s", recovery.get("reconciled"), recovery.get("reconciled_task_ids"))
                if recovery.get("orphaned"):
                    logger.warning("marked missing safe RQ jobs orphaned count=%s ids=%s", recovery.get("orphaned"), recovery.get("orphaned_task_ids"))
                if recovery.get("failed"):
                    logger.warning("reconciled failed RQ jobs count=%s ids=%s", recovery.get("failed"), recovery.get("failed_task_ids"))
                next_recovery_at = now_mono + 60.0
            for row in schedule_due_jobs(redis):
                logger.info("scheduled %s task_id=%s ok=%s", row["task_type"], row.get("task_id"), row.get("ok"))
        except Exception:
            logger.exception("Seller OS scheduler iteration failed")
        time.sleep(30)


if __name__ == "__main__":
    run_forever()
