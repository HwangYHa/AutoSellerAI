"""Explicit Seller OS domain state machines.

UI code must not invent statuses.  External integration code may report a raw
status, but application services translate it into one of these canonical states.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class StateMachine:
    transitions: dict[str, frozenset[str]]

    def can(self, current: str, target: str) -> bool:
        return target in self.transitions.get(current, frozenset())

    def require(self, current: str, target: str) -> None:
        if current == target:
            return
        if not self.can(current, target):
            raise ValueError(f"허용되지 않은 상태 전이: {current} -> {target}")


PRODUCT_STATES = StateMachine({
    "draft": frozenset({"review", "archived"}),
    "review": frozenset({"draft", "ready", "archived"}),
    "ready": frozenset({"review", "active", "paused", "archived"}),
    "active": frozenset({"paused", "archived"}),
    "paused": frozenset({"active", "archived"}),
    "archived": frozenset(),
})

LISTING_STATES = StateMachine({
    "draft": frozenset({"pending_approval", "archived"}),
    "pending_approval": frozenset({"draft", "publishing", "archived"}),
    "publishing": frozenset({"active", "failed"}),
    "active": frozenset({"paused", "failed", "archived"}),
    "paused": frozenset({"active", "archived"}),
    "failed": frozenset({"draft", "pending_approval", "archived"}),
    "archived": frozenset(),
})

ORDER_STATES = StateMachine({
    "new": frozenset({"exception", "ready_to_fulfill", "cancelled"}),
    "exception": frozenset({"ready_to_fulfill", "cancelled"}),
    "ready_to_fulfill": frozenset({"fulfilling", "exception", "cancelled"}),
    "fulfilling": frozenset({"shipped", "exception", "cancelled"}),
    "shipped": frozenset({"completed", "exception"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
})

ORDER_ITEM_STATES = StateMachine({
    "new": frozenset({"exception", "ready", "cancelled"}),
    "exception": frozenset({"ready", "cancelled"}),
    "ready": frozenset({"approved", "exception", "cancelled"}),
    "approved": frozenset({"ordered", "exception", "cancelled"}),
    "ordered": frozenset({"shipped", "exception", "cancelled"}),
    "shipped": frozenset({"completed", "exception"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
})

FULFILLMENT_STATES = StateMachine({
    "pending_approval": frozenset({"approved", "cancelled"}),
    "approved": frozenset({"ordering", "cancelled"}),
    "ordering": frozenset({"ordered", "failed"}),
    "ordered": frozenset({"shipping", "shipped", "failed", "cancelled"}),
    "shipping": frozenset({"shipped", "failed"}),
    "shipped": frozenset({"completed", "failed"}),
    "completed": frozenset(),
    "failed": frozenset({"pending_approval", "approved", "cancelled"}),
    "cancelled": frozenset(),
})

OFFER_VERIFICATION_STATES = StateMachine({
    "unverified": frozenset({"verified", "needs_review"}),
    "needs_review": frozenset({"verified", "invalidated"}),
    "verified": frozenset({"stale", "invalidated"}),
    "stale": frozenset({"verified", "needs_review", "invalidated"}),
    "invalidated": frozenset(),
})

SETTLEMENT_STATES = StateMachine({
    "estimated": frozenset({"confirmed"}),
    "confirmed": frozenset(),
})

CLAIM_STATES = StateMachine({
    "requested": frozenset({"approved", "processing", "completed", "rejected", "cancelled"}),
    "approved": frozenset({"processing", "completed", "rejected", "cancelled"}),
    "processing": frozenset({"completed", "rejected", "cancelled"}),
    "completed": frozenset(),
    "rejected": frozenset(),
    "cancelled": frozenset(),
})

APPROVAL_STATES = StateMachine({
    "pending": frozenset({"approved", "rejected", "expired", "cancelled"}),
    "approved": frozenset({"consumed", "cancelled", "expired"}),
    "rejected": frozenset(),
    "consumed": frozenset(),
    "expired": frozenset(),
    "cancelled": frozenset(),
})


def _resolve_transition_tenant_id(db, row: Any, entity_type: str) -> int:
    """Resolve tenant ownership even for child rows without a tenant_id column."""
    from app.os.saas_models import DEFAULT_TENANT_ID

    direct = getattr(row, "tenant_id", None)
    if direct:
        return int(direct)

    try:
        from app.os.models import OSFulfillment, OSSalesOrder, OSSalesOrderItem

        if entity_type == "order_item" or isinstance(row, OSSalesOrderItem):
            order = db.query(OSSalesOrder).filter_by(id=int(row.order_id)).first()
            return int(getattr(order, "tenant_id", DEFAULT_TENANT_ID) or DEFAULT_TENANT_ID)

        if entity_type == "fulfillment" or isinstance(row, OSFulfillment):
            item = db.query(OSSalesOrderItem).filter_by(id=int(row.order_item_id)).first()
            order = (
                db.query(OSSalesOrder).filter_by(id=int(item.order_id)).first()
                if item else None
            )
            return int(getattr(order, "tenant_id", DEFAULT_TENANT_ID) or DEFAULT_TENANT_ID)
    except Exception:
        pass

    return int(DEFAULT_TENANT_ID)


def transition_status(
    db,
    row: Any,
    machine: StateMachine,
    target: str,
    *,
    entity_type: str,
    actor: str = "system",
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    status_attr: str = "status",
) -> str:
    """Validate, apply and audit one canonical status transition.

    The transition event is written in the same database transaction as the
    domain row. Callers remain responsible for commit/rollback.
    """
    current = str(getattr(row, status_attr, "") or "")
    target = str(target or "")
    if current == target:
        return current

    machine.require(current, target)
    setattr(row, status_attr, target)

    from app.os.domain_events import stage_workflow_event
    from app.os.outbox import record_state_transition
    tenant_id = _resolve_transition_tenant_id(db, row, entity_type)
    entity_id = str(getattr(row, "id", ""))
    transition = record_state_transition(
        db,
        tenant_id=tenant_id,
        entity_type=entity_type,
        entity_id=entity_id,
        from_state=current,
        to_state=target,
        reason=reason,
        actor=actor,
        metadata=metadata or {},
    )
    stage_workflow_event(
        db,
        tenant_id=tenant_id,
        workflow_event_type=f"{entity_type}.state.changed",
        aggregate_type=entity_type,
        aggregate_id=entity_id,
        facts={
            "entity_type": entity_type,
            "entity_id": entity_id,
            "from_state": current,
            "to_state": target,
            "reason": reason,
            "actor": actor,
            "metadata": metadata or {},
        },
        event_key=f"workflow:state-transition:{transition.id}",
    )
    return target



def transition_to_reachable_status(
    db,
    row: Any,
    machine: StateMachine,
    target: str,
    *,
    entity_type: str,
    actor: str = "system",
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    status_attr: str = "status",
) -> list[str]:
    """Advance through the shortest valid state-machine path to an observed state.

    Marketplace collection can skip intermediate states between polling cycles.
    Rather than directly assigning a later state, this helper records every valid
    canonical transition. If no forward path exists, the caller gets ValueError
    and may preserve the current state while recording an observation conflict.
    """
    current = str(getattr(row, status_attr, "") or "")
    target = str(target or "")
    if current == target:
        return [current]

    queue: list[list[str]] = [[current]]
    visited = {current}
    path: list[str] | None = None
    while queue:
        candidate = queue.pop(0)
        state = candidate[-1]
        for next_state in machine.transitions.get(state, frozenset()):
            if next_state in visited:
                continue
            next_path = [*candidate, next_state]
            if next_state == target:
                path = next_path
                queue = []
                break
            visited.add(next_state)
            queue.append(next_path)

    if not path:
        raise ValueError(f"도달 가능한 상태 전이 경로가 없습니다: {current} -> {target}")

    base_metadata = dict(metadata or {})
    base_metadata["observed_target"] = target
    for next_state in path[1:]:
        transition_status(
            db,
            row,
            machine,
            next_state,
            entity_type=entity_type,
            actor=actor,
            reason=reason,
            metadata=base_metadata,
            status_attr=status_attr,
        )
    return path
