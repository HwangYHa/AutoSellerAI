"""Transactional foundations for Commerce OS v4.

Domain code should stage external side effects in the same database transaction
as the business state change. A dispatcher can then deliver those events to RQ,
SQS or another broker without risking DB/marketplace split-brain.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.os.saas_models import DEFAULT_TENANT_ID, OSOutboxEvent, OSStateTransitionEvent


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))


def stage_outbox_event(
    db: Session,
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str | int,
    payload: dict[str, Any] | None = None,
    tenant_id: int = DEFAULT_TENANT_ID,
    event_key: str = "",
    queue_name: str = "default",
    is_dangerous: bool = False,
    available_at: datetime | None = None,
    max_attempts: int = 12,
) -> OSOutboxEvent:
    """Stage one durable event inside the caller's existing transaction.

    This function intentionally does not commit. The business row and outbox row
    therefore succeed or roll back together.
    """
    key = str(event_key or "").strip() or uuid4().hex
    existing = db.query(OSOutboxEvent).filter_by(event_key=key).first()
    if existing is not None:
        return existing

    row = OSOutboxEvent(
        tenant_id=int(tenant_id),
        event_key=key,
        event_type=str(event_type).strip(),
        aggregate_type=str(aggregate_type).strip(),
        aggregate_id=str(aggregate_id),
        payload_json=_dumps(payload or {}),
        queue_name=str(queue_name or "default").strip() or "default",
        is_dangerous=bool(is_dangerous),
        idempotency_key=key,
        status="pending",
        attempts=0,
        max_attempts=max(1, int(max_attempts)),
        available_at=available_at or datetime.utcnow(),
        last_error="",
    )
    db.add(row)
    db.flush()
    return row


def record_state_transition(
    db: Session,
    *,
    entity_type: str,
    entity_id: str | int,
    from_state: str,
    to_state: str,
    reason: str = "",
    actor: str = "system",
    metadata: dict[str, Any] | None = None,
    tenant_id: int = DEFAULT_TENANT_ID,
) -> OSStateTransitionEvent:
    """Append an immutable state transition record inside the caller transaction."""
    row = OSStateTransitionEvent(
        tenant_id=int(tenant_id),
        entity_type=str(entity_type).strip(),
        entity_id=str(entity_id),
        from_state=str(from_state or ""),
        to_state=str(to_state).strip(),
        reason=str(reason or "")[:500],
        actor=str(actor or "system")[:120],
        metadata_json=_dumps(metadata or {}),
    )
    db.add(row)
    db.flush()
    return row


def claim_outbox_events(
    db: Session,
    *,
    limit: int = 100,
    tenant_id: int | None = None,
    now: datetime | None = None,
) -> list[OSOutboxEvent]:
    """Claim dispatchable events.

    PostgreSQL uses row-level SKIP LOCKED so multiple dispatcher workers may run
    concurrently. SQLite/test mode uses the same query without SKIP LOCKED.
    Caller owns the surrounding transaction and must commit the claim.
    """
    current = now or datetime.utcnow()
    query = db.query(OSOutboxEvent).filter(
        OSOutboxEvent.status.in_(["pending", "retry"]),
        OSOutboxEvent.available_at <= current,
        or_(
            OSOutboxEvent.next_attempt_at.is_(None),
            OSOutboxEvent.next_attempt_at <= current,
        ),
    )
    if tenant_id is not None:
        query = query.filter(OSOutboxEvent.tenant_id == int(tenant_id))

    query = query.order_by(OSOutboxEvent.id).limit(max(1, min(int(limit), 1000)))
    bind = db.get_bind()
    if getattr(bind.dialect, "name", "") == "postgresql":
        query = query.with_for_update(skip_locked=True)

    rows = query.all()
    for row in rows:
        row.status = "processing"
        row.attempts = int(row.attempts or 0) + 1
        row.updated_at = current
    db.flush()
    return rows


def mark_outbox_succeeded(db: Session, event: OSOutboxEvent, *, now: datetime | None = None) -> None:
    current = now or datetime.utcnow()
    event.status = "succeeded"
    event.processed_at = current
    event.published_at = current
    event.next_attempt_at = None
    event.last_error = ""
    event.updated_at = current
    db.add(event)


def mark_outbox_failed(
    db: Session,
    event: OSOutboxEvent,
    error: str,
    *,
    now: datetime | None = None,
) -> None:
    current = now or datetime.utcnow()
    attempts = max(1, int(event.attempts or 0))
    max_attempts = max(1, int(event.max_attempts or 1))
    event.last_error = str(error or "")[:4000]
    event.updated_at = current
    if attempts >= max_attempts:
        event.status = "dead"
        event.next_attempt_at = None
    else:
        event.status = "retry"
        delay_seconds = min(3600, 5 * (2 ** min(attempts - 1, 9)))
        event.next_attempt_at = current + timedelta(seconds=delay_seconds)
    db.add(event)
