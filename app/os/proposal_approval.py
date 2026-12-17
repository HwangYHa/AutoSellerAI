"""Bridge durable AI/Workflow proposals into the canonical approval gate."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.approvals import request_approval
from app.os.automation_models import OSAIActionProposal
from app.os.models import OSApprovalRequest
from app.os.schema import ensure_os_schema


SUPPORTED_PROPOSAL_ACTIONS = {
    "marketplace.price.update",
    "marketplace.stock.update",
    "marketplace.tracking.register",
    "supplier.offer.switch",
}

_REQUIRED_FIELDS: dict[str, tuple[str, ...]] = {
    "marketplace.price.update": ("platform", "external_product_id", "price_krw"),
    "marketplace.stock.update": ("platform", "external_product_id", "quantity"),
    "marketplace.tracking.register": (
        "platform",
        "external_order_id",
        "external_order_item_id",
        "delivery_company",
        "tracking_number",
    ),
    "supplier.offer.switch": ("listing_variant_id", "to_offer_id"),
}


def _loads(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _validate_payload(action_type: str, payload: dict[str, Any]) -> None:
    if action_type not in SUPPORTED_PROPOSAL_ACTIONS:
        raise ValueError(f"현재 Proposal 승인 실행을 지원하지 않는 action입니다: {action_type}")
    missing = [
        field for field in _REQUIRED_FIELDS[action_type]
        if payload.get(field) in (None, "")
    ]
    if missing:
        raise ValueError(f"Proposal payload 필수값 누락: {', '.join(missing)}")
    if action_type == "marketplace.price.update" and int(payload.get("price_krw") or 0) <= 0:
        raise ValueError("price_krw는 0보다 커야 합니다.")
    if action_type == "marketplace.stock.update" and int(payload.get("quantity") or 0) < 0:
        raise ValueError("quantity는 0 이상이어야 합니다.")


def ensure_proposal_approval(
    *,
    tenant_id: int,
    proposal_id: int,
    requested_by: str = "ai-agent",
    ttl_minutes: int = 180,
) -> dict[str, Any]:
    """Create/reuse a canonical approval request for one action proposal."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        proposal = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.id == int(proposal_id),
            OSAIActionProposal.tenant_id == tid,
        ).first()
        if proposal is None:
            raise LookupError("AI Action Proposal을 찾을 수 없습니다.")
        if proposal.status in {"executed", "dismissed", "expired"}:
            raise ValueError(f"승인 요청으로 전환할 수 없는 Proposal 상태입니다: {proposal.status}")
        action_type = str(proposal.action_type or "")
        payload = _loads(proposal.payload_json)
        title = str(proposal.title or "")
        summary = str(proposal.summary or "")
        risk_level = str(proposal.risk_level or "high")

    _validate_payload(action_type, payload)
    approval = request_approval(
        tenant_id=tid,
        action_type=action_type,
        entity_type="ai_proposal",
        entity_id=int(proposal_id),
        payload=payload,
        summary=(title + (" — " + summary if summary else ""))[:500],
        risk_level=risk_level,
        requested_by=requested_by,
        ttl_minutes=ttl_minutes,
    )

    with get_db() as db:
        proposal = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.id == int(proposal_id),
            OSAIActionProposal.tenant_id == tid,
        ).first()
        if proposal and proposal.status == "draft":
            proposal.status = "approval_required"
            db.commit()

    return {
        "ok": True,
        "proposal_id": int(proposal_id),
        "approval_id": int(approval["approval_id"]),
        "approval_status": str(approval["status"]),
        "reused": bool(approval.get("reused")),
    }


def mark_proposal_executed(
    *,
    tenant_id: int,
    approval_id: int,
) -> None:
    """Mark an AI proposal executed after its approved command succeeds."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        approval = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.id == int(approval_id),
            OSApprovalRequest.tenant_id == tid,
        ).first()
        if not approval or approval.entity_type != "ai_proposal":
            return
        try:
            proposal_id = int(approval.entity_id)
        except Exception:
            return
        proposal = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.id == proposal_id,
            OSAIActionProposal.tenant_id == tid,
        ).first()
        if proposal:
            proposal.status = "executed"
            proposal.resolved_at = datetime.utcnow()
            db.commit()
