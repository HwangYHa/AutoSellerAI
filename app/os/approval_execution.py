"""Stage an already-approved action into the durable Commerce OS command path."""
from __future__ import annotations

import json
from typing import Any

from app.db import get_db
from app.os.commands import stage_command
from app.os.models import OSApprovalRequest
from app.os.schema import ensure_os_schema


_ACTION_EVENT = {
    "marketplace.price.update": "marketplace.price.update",
    "marketplace.stock.update": "marketplace.stock.update",
    "marketplace.tracking.register": "marketplace.tracking.register",
    "marketplace.publish": "marketplace.listing.publish",
    "supplier.order": "supplier.order.create",
    "supplier.offer.switch": "supplier.offer.switch",
    "ai.image.generate": "ai.image.generate",
}


def _loads(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def stage_approved_action(
    *,
    tenant_id: int,
    approval_id: int,
    actor: str = "user",
) -> dict[str, Any]:
    """Convert one approved request into an Outbox command without executing it."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        approval = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.id == int(approval_id),
            OSApprovalRequest.tenant_id == tid,
        ).first()
        if approval is None:
            raise LookupError("승인 요청을 찾을 수 없습니다.")
        if approval.status != "approved":
            raise ValueError(f"approved 상태에서만 실행할 수 있습니다: {approval.status}")
        action_type = str(approval.action_type or "")
        correlation_id = str(approval.correlation_id or f"approval:{approval.id}")
        payload = _loads(approval.payload_json)

    event_type = _ACTION_EVENT.get(action_type)
    if not event_type:
        raise ValueError(f"현재 승인 실행을 지원하지 않는 action입니다: {action_type}")

    if action_type in {"marketplace.publish", "supplier.order", "ai.image.generate"}:
        command_payload = {"approval_id": int(approval_id), "_tenant_id": tid}
    else:
        command_payload = {
            **payload,
            "approval_id": int(approval_id),
            "_tenant_id": tid,
        }

    result = stage_command(
        tenant_id=tid,
        event_type=event_type,
        aggregate_type="approval",
        aggregate_id=int(approval_id),
        payload=command_payload,
        event_key=f"tenant:{tid}:{event_type}:approval:{int(approval_id)}",
        correlation_id=correlation_id,
    )
    return {
        **result,
        "approval_id": int(approval_id),
        "action_type": action_type,
        "actor": str(actor or "user"),
    }
