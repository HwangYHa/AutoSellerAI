"""Recovery/reconciliation for Seller OS safe background tasks.

The DB journal and RQ can temporarily diverge after process restarts or SQLite
contention. Recovery reconciles terminal RQ state when available, preserves active
jobs, and marks genuinely missing safe jobs as ``orphaned`` rather than pretending
the underlying business operation itself failed.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Callable

from redis import Redis
from rq.exceptions import NoSuchJobError
from rq.job import Job
from rq.registry import FailedJobRegistry

from app.config import get_settings
from app.db import get_db
from app.os.models import OSBackgroundTask
from app.os.schema import ensure_os_schema
from app.os.tasks import COMMERCE_QUEUE_NAMES
from app.sqlite_runtime import retry_sqlite_write

SAFE_RECOVERABLE_TYPES = {
    "legacy_bridge",
    "catalog_sync",
    "supplier_offer_sync",
    "order_sync",
    "claim_sync",
    "inquiry_sync",
    "settlement_sync",
    "data_reconcile",
    "pricing_watch",
    "image_repair",
    "automation_event",
}
STALE_QUEUED_MINUTES = 15
STALE_RUNNING_MINUTES = 45
ACTIVE_RQ_STATUSES = {"queued", "started", "deferred", "scheduled"}
SUCCESS_RQ_STATUSES = {"finished"}
FAILED_RQ_STATUSES = {"failed", "stopped", "canceled", "cancelled"}


def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_connect_timeout=2, socket_timeout=3)


def _loads(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _with_task_meta(result: Any, **meta: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        payload = dict(result)
    else:
        payload = {"value": result}
    current = payload.get("_task_meta")
    task_meta = dict(current) if isinstance(current, dict) else {}
    task_meta.update(meta)
    payload["_task_meta"] = task_meta
    return payload


def _task_meta(value: str) -> dict[str, Any]:
    payload = _loads(value)
    meta = payload.get("_task_meta")
    return meta if isinstance(meta, dict) else payload


def _rq_job_snapshot(redis: Redis, job_id: str) -> dict[str, Any]:
    try:
        job = Job.fetch(job_id, connection=redis)
    except NoSuchJobError:
        return {"exists": False, "status": "missing"}

    status_obj = job.get_status(refresh=True)
    status = str(getattr(status_obj, "value", status_obj)).lower()
    snapshot: dict[str, Any] = {"exists": True, "status": status}
    if status in SUCCESS_RQ_STATUSES:
        snapshot["result"] = job.result
    elif status in FAILED_RQ_STATUSES:
        snapshot["error"] = (getattr(job, "exc_info", None) or "RQ job failed")[-4000:]
    return snapshot


def _persist_reconciliation(task_id: int, status: str, *, result: Any = None, error: str = "", now: datetime) -> None:
    def operation() -> None:
        with get_db() as db:
            row = db.query(OSBackgroundTask).filter_by(id=int(task_id)).first()
            if not row:
                return
            row.status = status
            row.finished_at = now if status in {"succeeded", "failed", "orphaned", "cancelled"} else row.finished_at
            row.error = error[:4000]
            current = result if result is not None else _loads(row.result_json)
            row.result_json = _dumps(_with_task_meta(
                current,
                reconciled_at=now.isoformat(),
                reconciled_status=status,
            ))
            if status == "succeeded":
                row.progress_pct = 100
            db.commit()

    retry_sqlite_write(operation, attempts=6)


def prune_missing_failed_registry_entries(
    redis: Redis | None = None,
    *,
    queue_names: tuple[str, ...] | list[str] | None = None,
    max_per_queue: int = 500,
) -> dict[str, Any]:
    """Remove only FailedJobRegistry pointers whose RQ job hash no longer exists.

    This never requeues, retries or deletes a real job. It only removes broken
    sorted-set references left behind after job metadata expired or was removed.
    The DB task journal remains the durable source for historical failures.
    """
    redis = redis or _redis()
    names = tuple(queue_names or COMMERCE_QUEUE_NAMES)
    removed: dict[str, list[str]] = {}
    checked = 0
    errors: dict[str, str] = {}

    for queue_name in names:
        registry = FailedJobRegistry(name=str(queue_name), connection=redis)
        try:
            job_ids = registry.get_job_ids(start=0, end=max(0, int(max_per_queue) - 1), cleanup=True)
        except Exception as exc:
            errors[str(queue_name)] = f"{type(exc).__name__}: {exc}"[:300]
            continue

        missing: list[str] = []
        for job_id in job_ids:
            checked += 1
            normalized = str(job_id)
            try:
                Job.fetch(normalized, connection=redis)
            except NoSuchJobError:
                missing.append(normalized)
            except Exception as exc:
                errors[f"{queue_name}:{normalized}"] = f"{type(exc).__name__}: {exc}"[:300]

        for job_id in missing:
            registry.remove(job_id, delete_job=False)

        if missing:
            removed[str(queue_name)] = missing

    return {
        "ok": not errors,
        "checked": checked,
        "removed": sum(len(ids) for ids in removed.values()),
        "removed_by_queue": removed,
        "errors": errors,
    }

def task_journal_diagnostics(*, tenant_id: int = 1, limit: int = 25, now: datetime | None = None) -> dict[str, Any]:
    """Read-only operational counters; no task deletes or retries.

    Error bodies may contain addresses/keys from remote API responses. Return
    coarse error categories rather than raw stack traces to the browser.
    """
    from sqlalchemy import func

    ensure_os_schema()
    now = now or datetime.utcnow()
    queued_before = now - timedelta(minutes=STALE_QUEUED_MINUTES)
    running_before = now - timedelta(minutes=STALE_RUNNING_MINUTES)
    failures_since = now - timedelta(hours=24)
    with get_db() as db:
        base = db.query(OSBackgroundTask).filter(OSBackgroundTask.tenant_id == int(tenant_id))
        stale_queued = base.filter(
            OSBackgroundTask.status == "queued",
            OSBackgroundTask.created_at < queued_before,
        ).count()
        stale_running = base.filter(
            OSBackgroundTask.status == "running",
            OSBackgroundTask.started_at.isnot(None),
            OSBackgroundTask.started_at < running_before,
        ).count()
        failures = base.filter(
            OSBackgroundTask.status.in_(["failed", "orphaned"]),
            OSBackgroundTask.created_at >= failures_since,
        )
        failed_24h = failures.count()
        grouped = (
            db.query(OSBackgroundTask.task_type, func.count(OSBackgroundTask.id))
            .filter(
                OSBackgroundTask.tenant_id == int(tenant_id),
                OSBackgroundTask.status.in_(["failed", "orphaned"]),
                OSBackgroundTask.created_at >= failures_since,
            )
            .group_by(OSBackgroundTask.task_type)
            .order_by(func.count(OSBackgroundTask.id).desc())
            .limit(12)
            .all()
        )
        recent = failures.order_by(OSBackgroundTask.id.desc()).limit(max(1, min(int(limit), 50))).all()
        errors = []
        for task in recent:
            message = (task.error or "").lower()
            if "404" in message or "not found" in message:
                category = "API_NOT_FOUND"
            elif "401" in message or "403" in message or "unauthorized" in message:
                category = "API_AUTH"
            elif "timeout" in message or "timed out" in message:
                category = "TIMEOUT"
            elif "stringdatarighttruncation" in message:
                category = "DATA_LENGTH"
            elif "locked" in message or "deadlock" in message:
                category = "DB_CONTENTION"
            else:
                category = "OTHER"
            errors.append({
                "id": int(task.id),
                "task_type": task.task_type,
                "queue": task.queue_name,
                "status": task.status,
                "category": category,
                "created_at": task.created_at.isoformat() if task.created_at else None,
            })
    return {
        "ok": True, "stale_queued": stale_queued, "stale_running": stale_running,
        "failed_24h": failed_24h,
        "by_type": [{"task_type": kind, "count": count} for kind, count in grouped],
        "recent": errors,
        "safe_recovery_description": (
            "기록과 Redis 상태를 비교해 안전 작업만 조정합니다. "
            "기존 실패 작업을 일괄 재실행하거나 발주·상품 등록 작업을 자동 실행하지 않습니다."
        ),
    }


def recover_stale_safe_tasks(
    redis: Redis | None = None,
    *,
    now: datetime | None = None,
    job_snapshot: Callable[[Redis, str], dict[str, Any]] | None = None,
    tenant_id: int | None = None,
) -> dict[str, Any]:
    """Reconcile stale safe tasks without turning missing queue metadata into a fake business failure."""
    ensure_os_schema()
    redis = redis or _redis()
    now = now or datetime.utcnow()
    queued_before = now - timedelta(minutes=STALE_QUEUED_MINUTES)
    running_before = now - timedelta(minutes=STALE_RUNNING_MINUTES)
    snapshotter = job_snapshot or _rq_job_snapshot

    with get_db() as db:
        query = db.query(OSBackgroundTask).filter(
            OSBackgroundTask.task_type.in_(SAFE_RECOVERABLE_TYPES),
            OSBackgroundTask.status.in_(["queued", "running"]),
        )
        if tenant_id is not None:
            query = query.filter(OSBackgroundTask.tenant_id == int(tenant_id))
        candidates = query.order_by(OSBackgroundTask.id.asc()).all()
        candidate_rows = [
            {
                "id": row.id,
                "status": row.status,
                "created_at": row.created_at,
                "started_at": row.started_at,
                "result_json": row.result_json,
            }
            for row in candidates
        ]

    reconciled: list[int] = []
    orphaned: list[int] = []
    kept: list[int] = []
    failed: list[int] = []

    for row in candidate_rows:
        stale = False
        if row["status"] == "queued" and row["created_at"] and row["created_at"] < queued_before:
            stale = True
        elif row["status"] == "running" and row["started_at"] and row["started_at"] < running_before:
            stale = True
        if not stale:
            continue

        meta = _task_meta(row["result_json"])
        job_id = str(meta.get("rq_job_id") or f"os-task-{row['id']}")
        try:
            snap = snapshotter(redis, job_id)
        except Exception:
            kept.append(row["id"])
            continue

        rq_status = str(snap.get("status") or "unknown").lower()
        if snap.get("exists") and rq_status in ACTIVE_RQ_STATUSES:
            kept.append(row["id"])
            continue

        if snap.get("exists") and rq_status in SUCCESS_RQ_STATUSES:
            _persist_reconciliation(row["id"], "succeeded", result=snap.get("result"), now=now)
            reconciled.append(row["id"])
            continue

        if snap.get("exists") and rq_status in FAILED_RQ_STATUSES:
            _persist_reconciliation(
                row["id"],
                "failed",
                error=f"RQ terminal status={rq_status}: {snap.get('error') or 'job failed'}",
                now=now,
            )
            failed.append(row["id"])
            continue

        _persist_reconciliation(
            row["id"],
            "orphaned",
            error=(
                f"자동 복구: {row['status']} 상태가 장시간 지속되었으나 RQ job({job_id})을 확인할 수 없습니다. "
                "업무 실패로 단정하지 않고 orphaned로 분리했으며, 안전 동기화 작업은 다음 스케줄에서 다시 실행할 수 있습니다."
            ),
            now=now,
        )
        orphaned.append(row["id"])

    return {
        "ok": True,
        "reconciled": len(reconciled),
        "reconciled_task_ids": reconciled,
        "orphaned": len(orphaned),
        "orphaned_task_ids": orphaned,
        "failed": len(failed),
        "failed_task_ids": failed,
        "kept_active": kept,
    }
