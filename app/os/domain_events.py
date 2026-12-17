"""Durable domain events feeding Commerce OS Workflow rules."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy.orm import Session

from app.db import get_db
from app.os.outbox import stage_outbox_event
from app.os.saas_models import DEFAULT_TENANT_ID


WORKFLOW_OUTBOX_EVENT = "automation.event.evaluate"


def _stable_hash(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def stage_workflow_event(
    db: Session,
    *,
    workflow_event_type: str,
    aggregate_type: str,
    aggregate_id: str | int,
    facts: dict[str, Any],
    tenant_id: int = DEFAULT_TENANT_ID,
    event_key: str = "",
) :
    """Persist a Workflow evaluation request in the caller transaction."""
    event_type = str(workflow_event_type or "").strip()
    if not event_type:
        raise ValueError("workflow_event_type is required")
    payload = {
        "tenant_id": int(tenant_id),
        "workflow_event_type": event_type,
        "facts": facts or {},
    }
    key = str(event_key or "").strip()
    if not key:
        key = (
            f"workflow:{int(tenant_id)}:{event_type}:{aggregate_type}:"
            f"{aggregate_id}:{_stable_hash(facts or {})}"
        )
    return stage_outbox_event(
        db,
        tenant_id=int(tenant_id),
        event_type=WORKFLOW_OUTBOX_EVENT,
        aggregate_type=str(aggregate_type or "domain"),
        aggregate_id=aggregate_id,
        payload=payload,
        event_key=key,
        queue_name="automation",
        is_dangerous=False,
    )


def emit_workflow_event(
    *,
    workflow_event_type: str,
    aggregate_type: str,
    aggregate_id: str | int,
    facts: dict[str, Any],
    tenant_id: int = DEFAULT_TENANT_ID,
    event_key: str = "",
) -> dict[str, Any]:
    """Persist and commit a Workflow event when no caller transaction exists."""
    with get_db() as db:
        row = stage_workflow_event(
            db,
            tenant_id=int(tenant_id),
            workflow_event_type=workflow_event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            facts=facts,
            event_key=event_key,
        )
        db.commit()
        return {
            "outbox_event_id": int(row.id),
            "event_key": str(row.event_key),
            "status": str(row.status),
        }
