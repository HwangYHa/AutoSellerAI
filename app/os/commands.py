"""Durable command staging for Commerce OS v4."""
from __future__ import annotations

from typing import Any

from app.db import get_db
from app.observability import current_request_id
from app.os.outbox import stage_outbox_event
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.schema import ensure_os_schema


COMMAND_ROUTES: dict[str, tuple[str, str]] = {
    "marketplace.listing.publish": ("listing_publish", "dangerous"),
    "supplier.order.create": ("supplier_order", "dangerous"),
    "supplier.offer.switch": ("supplier_offer_switch", "dangerous"),
    "marketplace.price.update": ("marketplace_command", "dangerous"),
    "marketplace.stock.update": ("marketplace_command", "dangerous"),
    "marketplace.tracking.register": ("marketplace_command", "dangerous"),
    "ai.image.generate": ("paid_ai_generation", "dangerous"),
    "automation.event.evaluate": ("automation_event", "automation"),
}


def command_route(event_type: str) -> tuple[str, str]:
    try:
        return COMMAND_ROUTES[str(event_type)]
    except KeyError as exc:
        raise ValueError(f"지원하지 않는 command event: {event_type}") from exc


def stage_command(
    *,
    event_type: str,
    aggregate_type: str,
    aggregate_id: str | int,
    payload: dict[str, Any],
    event_key: str,
    tenant_id: int = DEFAULT_TENANT_ID,
    correlation_id: str = "",
) -> dict[str, Any]:
    """Persist a command in PostgreSQL before any broker interaction."""
    ensure_os_schema()
    command_route(event_type)
    with get_db() as db:
        row = stage_outbox_event(
            db,
            tenant_id=int(tenant_id),
            event_type=event_type,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
            event_key=event_key,
            correlation_id=str(correlation_id or current_request_id() or ""),
        )
        db.commit()
        return {
            "ok": True,
            "outbox_event_id": int(row.id),
            "event_key": str(row.event_key),
            "event_type": str(row.event_type),
            "status": str(row.status),
            "correlation_id": str(row.correlation_id or ""),
        }
