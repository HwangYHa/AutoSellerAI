from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.db import get_db
from app.os.approval_execution import stage_approved_action
from app.os.approvals import decide_approval
from app.os.automation_engine import create_ai_action_proposal
from app.os.automation_models import OSAIActionProposal
from app.os.models import OSApprovalRequest, OSOperationExecution
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema
from app.os.tasks import _task_callable


def _create_price_proposal(price_krw: int = 18900):
    token = uuid4().hex
    proposal = create_ai_action_proposal(
        tenant_id=1,
        proposal_key=f"pytest-price-{token}",
        source="pytest",
        title="가격 변경 검토",
        summary="approval execution regression",
        action_type="marketplace.price.update",
        payload={
            "listing_id": 900000 + int(token[:4], 16),
            "product_id": 800000 + int(token[4:8], 16),
            "platform": "coupang",
            "account_key": "default",
            "external_product_id": f"CP-{token}",
            "price_krw": int(price_krw),
            "current_price_krw": 15900,
        },
        evidence={"pytest": True},
        risk_level="high",
        status="approval_required",
    )
    assert proposal.get("approval_id")
    return proposal


def _cleanup(proposal_id: int, approval_id: int):
    with get_db() as db:
        operations = db.query(OSOperationExecution).filter(
            OSOperationExecution.approval_id == int(approval_id)
        ).all()
        for row in operations:
            db.delete(row)

        outbox = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.aggregate_type == "approval",
            OSOutboxEvent.aggregate_id == str(int(approval_id)),
        ).all()
        for row in outbox:
            db.delete(row)

        approval = db.get(OSApprovalRequest, int(approval_id))
        if approval:
            db.delete(approval)

        proposal = db.get(OSAIActionProposal, int(proposal_id))
        if proposal:
            db.delete(proposal)
        db.commit()


def test_supported_ai_proposal_creates_canonical_pending_approval():
    ensure_os_schema()
    proposal = _create_price_proposal()
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])
    try:
        with get_db() as db:
            approval = db.get(OSApprovalRequest, approval_id)
            assert approval is not None
            assert approval.tenant_id == 1
            assert approval.entity_type == "ai_proposal"
            assert approval.entity_id == str(proposal_id)
            assert approval.action_type == "marketplace.price.update"
            assert approval.status == "pending"
            assert approval.payload_hash

            row = db.get(OSAIActionProposal, proposal_id)
            assert row.status == "approval_required"
    finally:
        _cleanup(proposal_id, approval_id)


def test_approved_action_stages_exact_payload_to_outbox():
    proposal = _create_price_proposal(price_krw=19900)
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])
    try:
        approved = decide_approval(
            approval_id,
            approve=True,
            actor="pytest",
            tenant_id=1,
        )
        assert approved["ok"] is True

        staged = stage_approved_action(
            tenant_id=1,
            approval_id=approval_id,
            actor="pytest",
        )
        assert staged["ok"] is True
        assert staged["event_type"] == "marketplace.price.update"

        with get_db() as db:
            outbox = db.get(OSOutboxEvent, int(staged["outbox_event_id"]))
            assert outbox is not None
            assert outbox.status == "pending"
            assert outbox.aggregate_type == "approval"
            assert outbox.aggregate_id == str(approval_id)
            assert '"price_krw": 19900' in outbox.payload_json or '"price_krw":19900' in outbox.payload_json
    finally:
        _cleanup(proposal_id, approval_id)


def test_marketplace_worker_executes_once_only_with_exact_approved_payload(monkeypatch):
    proposal = _create_price_proposal(price_krw=20900)
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])
    calls: list[tuple[str, int]] = []

    class FakeAdapter:
        def update_price(self, external_product_id: str, price_krw: int):
            calls.append((external_product_id, int(price_krw)))
            return SimpleNamespace(
                ok=True,
                canonical_product_id=external_product_id,
                raw={"price": int(price_krw)},
                error="",
            )

    monkeypatch.setattr(
        "app.integrations.marketplaces.get_marketplace_adapter",
        lambda platform, account_key="default": FakeAdapter(),
    )

    try:
        assert decide_approval(
            approval_id,
            approve=True,
            actor="pytest",
            tenant_id=1,
        )["ok"] is True

        worker = _task_callable("marketplace_command")
        payload = {
            **proposal["payload"],
            "approval_id": approval_id,
            "_tenant_id": 1,
            "_command_event_type": "marketplace.price.update",
            "_outbox_event_id": 123,
        }

        first = worker(payload)
        assert first["ok"] is True
        assert len(calls) == 1
        assert calls[0][1] == 20900

        second = worker(payload)
        assert second["ok"] is True
        assert second["reused"] is True
        assert len(calls) == 1

        with get_db() as db:
            approval = db.get(OSApprovalRequest, approval_id)
            proposal_row = db.get(OSAIActionProposal, proposal_id)
            assert approval.status == "consumed"
            assert proposal_row.status == "executed"
    finally:
        _cleanup(proposal_id, approval_id)


def test_marketplace_worker_blocks_payload_tampering_before_adapter_call(monkeypatch):
    proposal = _create_price_proposal(price_krw=21900)
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])
    calls: list[tuple[str, int]] = []

    class FakeAdapter:
        def update_price(self, external_product_id: str, price_krw: int):
            calls.append((external_product_id, int(price_krw)))
            return SimpleNamespace(
                ok=True,
                canonical_product_id=external_product_id,
                raw={},
                error="",
            )

    monkeypatch.setattr(
        "app.integrations.marketplaces.get_marketplace_adapter",
        lambda platform, account_key="default": FakeAdapter(),
    )

    try:
        assert decide_approval(
            approval_id,
            approve=True,
            actor="pytest",
            tenant_id=1,
        )["ok"] is True

        worker = _task_callable("marketplace_command")
        tampered = {
            **proposal["payload"],
            "price_krw": 21901,
            "approval_id": approval_id,
            "_tenant_id": 1,
            "_command_event_type": "marketplace.price.update",
        }

        with pytest.raises(RuntimeError, match="승인한 내용과 실행할 내용이 다릅니다"):
            worker(tampered)

        assert calls == []
        with get_db() as db:
            approval = db.get(OSApprovalRequest, approval_id)
            assert approval.status == "approved"
    finally:
        _cleanup(proposal_id, approval_id)



def test_marketplace_worker_blocks_action_type_reuse(monkeypatch):
    proposal = _create_price_proposal(price_krw=22900)
    proposal_id = int(proposal["id"])
    approval_id = int(proposal["approval_id"])
    calls: list[str] = []

    class FakeAdapter:
        def update_stock(self, external_product_id: str, quantity: int, *, external_item_id: str = ""):
            calls.append("update_stock")
            return SimpleNamespace(
                ok=True,
                canonical_product_id=external_product_id,
                raw={},
                error="",
            )

    monkeypatch.setattr(
        "app.integrations.marketplaces.get_marketplace_adapter",
        lambda platform, account_key="default": FakeAdapter(),
    )

    try:
        assert decide_approval(
            approval_id,
            approve=True,
            actor="pytest",
            tenant_id=1,
        )["ok"] is True

        worker = _task_callable("marketplace_command")
        reused_for_different_action = {
            **proposal["payload"],
            "quantity": 3,
            "approval_id": approval_id,
            "_tenant_id": 1,
            "_command_event_type": "marketplace.stock.update",
        }

        with pytest.raises(RuntimeError, match="승인한 작업 유형과 실행할 작업 유형이 다릅니다"):
            worker(reused_for_different_action)

        assert calls == []
    finally:
        _cleanup(proposal_id, approval_id)
