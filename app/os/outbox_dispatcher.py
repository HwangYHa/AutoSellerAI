"""PostgreSQL outbox -> Redis/RQ dispatcher.

The API only persists commands. This process is responsible for broker delivery.
PostgreSQL SKIP LOCKED lets multiple dispatchers scale horizontally later.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.commands import command_route
from app.os.outbox import claim_outbox_events, mark_outbox_failed, mark_outbox_succeeded
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema
from app.os.tasks import enqueue_task

logger = logging.getLogger(__name__)

POLL_SECONDS = max(0.2, float(os.getenv("OUTBOX_POLL_SECONDS", "1.0") or 1.0))
CLAIM_LIMIT = max(1, min(int(os.getenv("OUTBOX_CLAIM_LIMIT", "50") or 50), 500))
STALE_PROCESSING_SECONDS = max(30, int(os.getenv("OUTBOX_STALE_PROCESSING_SECONDS", "300") or 300))


def _loads(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {"value": data}
    except Exception:
        return {}


def recover_stale_claims(*, now: datetime | None = None) -> int:
    """Return abandoned processing claims to retry state."""
    current = now or datetime.utcnow()
    cutoff = current - timedelta(seconds=STALE_PROCESSING_SECONDS)
    with get_db() as db:
        rows = (
            db.query(OSOutboxEvent)
            .filter(
                OSOutboxEvent.status == "processing",
                OSOutboxEvent.updated_at <= cutoff,
            )
            .all()
        )
        for row in rows:
            row.status = "retry"
            row.next_attempt_at = current
            row.last_error = "dispatcher claim recovered after stale processing lease"
            row.updated_at = current
        if rows:
            db.commit()
        return len(rows)


def dispatch_once(*, limit: int = CLAIM_LIMIT) -> dict[str, Any]:
    ensure_os_schema()
    recover_stale_claims()

    with get_db() as db:
        rows = claim_outbox_events(db, limit=limit)
        claimed_ids = [int(row.id) for row in rows]
        db.commit()

    dispatched = 0
    failed = 0
    for event_id in claimed_ids:
        with get_db() as db:
            event = db.get(OSOutboxEvent, event_id)
            if event is None or event.status != "processing":
                continue
            try:
                task_type, routed_queue = command_route(event.event_type)
                stored_queue = str(event.queue_name or "default").strip()
                queue_name = routed_queue if stored_queue in {"", "default"} else stored_queue
                if queue_name != routed_queue:
                    raise RuntimeError(
                        f"OUTBOX_ROUTE_MISMATCH: stored={queue_name} expected={routed_queue}"
                    )
                if bool(event.is_dangerous) != (routed_queue == "dangerous"):
                    raise RuntimeError(
                        "OUTBOX_DANGER_FLAG_MISMATCH: dangerous metadata does not match command route"
                    )
                payload = _loads(event.payload_json)
                payload["_command_event_type"] = str(event.event_type)
                payload["_outbox_event_id"] = int(event.id)
                payload["_tenant_id"] = int(event.tenant_id)
                result = enqueue_task(
                    task_type,
                    payload,
                    queue_name=queue_name,
                    dedupe_key=f"outbox:{event.idempotency_key or event.event_key}",
                )
                if not result.get("ok"):
                    raise RuntimeError(result.get("error") or "RQ enqueue failed")
                mark_outbox_succeeded(db, event)
                db.commit()
                dispatched += 1
            except Exception as exc:
                mark_outbox_failed(db, event, f"{type(exc).__name__}: {exc}")
                db.commit()
                failed += 1
                logger.exception("outbox dispatch failed id=%s type=%s", event_id, event.event_type)

    return {"claimed": len(claimed_ids), "dispatched": dispatched, "failed": failed}


def run_forever() -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info("Commerce OS outbox dispatcher started")
    while True:
        try:
            result = dispatch_once()
            if result["claimed"]:
                logger.info(
                    "outbox claimed=%s dispatched=%s failed=%s",
                    result["claimed"],
                    result["dispatched"],
                    result["failed"],
                )
        except Exception:
            logger.exception("outbox dispatcher iteration failed")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    run_forever()
