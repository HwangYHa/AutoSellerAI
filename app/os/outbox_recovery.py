"""Operator-controlled recovery for dead Commerce OS Outbox events."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.commands import command_route
from app.os.models import OSApprovalRequest
from app.os.outbox import record_state_transition
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


def _loads(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def retry_dead_outbox_event(
    *,
    tenant_id: int,
    event_id: int,
    actor: str = "user",
    extra_attempts: int = 3,
) -> dict[str, Any]:
    """Move one dead Outbox event back to retry after operator validation.

    Attempt history is preserved. We only extend the retry budget so the event
    remains auditable. Downstream Approval + idempotency gates still execute
    before any external marketplace/supplier side effect.
    """
    ensure_os_schema()
    tid = int(tenant_id)
    now = datetime.utcnow()

    with get_db() as db:
        event = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.id == int(event_id),
            OSOutboxEvent.tenant_id == tid,
        ).first()
        if event is None:
            raise LookupError("Outbox 이벤트를 찾을 수 없습니다.")
        if event.status != "dead":
            raise ValueError(f"dead 상태의 Outbox만 수동 재시도할 수 있습니다: {event.status}")

        # Refuse unknown event types before touching the durable row.
        task_type, queue_name = command_route(str(event.event_type or ""))
        payload = _loads(event.payload_json)

        approval_id = int(payload.get("approval_id") or 0)
        if approval_id > 0:
            approval = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.id == approval_id,
                OSApprovalRequest.tenant_id == tid,
            ).first()
            if approval is None:
                raise ValueError("연결된 승인 요청을 찾을 수 없어 재시도할 수 없습니다.")
            if approval.status != "approved":
                raise ValueError(
                    f"승인 상태가 approved가 아니어서 재시도할 수 없습니다: {approval.status}"
                )

        previous_error = str(event.last_error or "")
        previous_attempts = int(event.attempts or 0)
        previous_max_attempts = int(event.max_attempts or 0)
        granted = max(1, min(int(extra_attempts or 3), 10))

        event.status = "retry"
        event.max_attempts = max(previous_max_attempts, previous_attempts + granted)
        event.next_attempt_at = now
        event.processed_at = None
        event.last_error = ""
        event.updated_at = now

        record_state_transition(
            db,
            tenant_id=tid,
            entity_type="outbox",
            entity_id=int(event.id),
            from_state="dead",
            to_state="retry",
            actor=str(actor or "user"),
            reason="operator dead-letter retry",
            metadata={
                "event_type": str(event.event_type or ""),
                "task_type": task_type,
                "queue_name": queue_name,
                "previous_attempts": previous_attempts,
                "previous_max_attempts": previous_max_attempts,
                "new_max_attempts": int(event.max_attempts),
                "previous_error": previous_error[:1000],
                "approval_id": approval_id or None,
            },
        )
        db.commit()
        db.refresh(event)
        return {
            "ok": True,
            "event_id": int(event.id),
            "event_type": str(event.event_type),
            "status": str(event.status),
            "attempts": int(event.attempts or 0),
            "max_attempts": int(event.max_attempts or 0),
            "next_attempt_at": event.next_attempt_at,
            "task_type": task_type,
            "queue_name": queue_name,
            "approval_id": approval_id or None,
        }
