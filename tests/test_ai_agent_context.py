from __future__ import annotations

import json
from uuid import uuid4

import pytest

from app.db import get_db
from app.os.ai_agent import query_operations_conversation
from app.os.ai_conversation import conversation_view
from app.os.automation_models import OSAgentConversation, OSAgentMessage
from app.os.saas_models import OSTenant
from app.os.schema import ensure_os_schema


def _cleanup_conversation(tenant_id: int, key: str) -> None:
    with get_db() as db:
        row = db.query(OSAgentConversation).filter(
            OSAgentConversation.tenant_id == int(tenant_id),
            OSAgentConversation.conversation_key == key,
        ).first()
        if row:
            for message in db.query(OSAgentMessage).filter_by(
                conversation_id=int(row.id)
            ).all():
                db.delete(message)
            db.delete(row)
            db.commit()


def test_operations_agent_multi_turn_keeps_intent_and_minimal_summary(monkeypatch):
    monkeypatch.setattr(
        "app.os.ai_planner.planner_for_runtime",
        lambda: __import__(
            "app.os.ai_planner", fromlist=["DeterministicPlanner"]
        ).DeterministicPlanner(),
    )

    first = query_operations_conversation(
        tenant_id=1,
        query="개발 진행률과 남은 작업 알려줘",
        limit=8,
    )
    key = first["conversation_id"]
    try:
        assert first["intent"] == "roadmap"
        assert first["planner"]["provider"] == "deterministic"
        assert len(first["history"]) == 2

        second = query_operations_conversation(
            tenant_id=1,
            query="그중 3개만 보여줘",
            conversation_id=key,
            limit=20,
        )
        assert second["conversation_id"] == key
        assert second["intent"] == "roadmap"
        assert second["planner"]["used_context"] is True
        assert second["planner"]["requested_limit"] == 3
        assert len(second["rows"]) <= 3
        assert len(second["history"]) == 4

        with get_db() as db:
            conversation = db.query(OSAgentConversation).filter_by(
                tenant_id=1,
                conversation_key=key,
            ).first()
            assert conversation is not None
            assert conversation.last_intent == "roadmap"

            assistant_messages = db.query(OSAgentMessage).filter_by(
                conversation_id=int(conversation.id),
                role="assistant",
            ).order_by(OSAgentMessage.id.asc()).all()
            assert len(assistant_messages) == 2
            for message in assistant_messages:
                summary = json.loads(message.result_summary_json)
                assert "row_count" in summary
                assert "proposal_ids" in summary
                assert "rows" not in summary
    finally:
        _cleanup_conversation(1, key)


def test_agent_conversation_is_tenant_isolated():
    ensure_os_schema()
    first = query_operations_conversation(
        tenant_id=1,
        query="개발 진행률 알려줘",
        limit=3,
    )
    key = first["conversation_id"]
    token = uuid4().hex

    with get_db() as db:
        tenant = OSTenant(
            slug=f"agent-{token}",
            name="Agent isolation tenant",
            status="active",
            plan_code="test",
            settings_json="{}",
        )
        db.add(tenant)
        db.commit()
        tenant_id = int(tenant.id)

    try:
        with pytest.raises(LookupError):
            conversation_view(
                tenant_id=tenant_id,
                conversation_key=key,
            )
    finally:
        _cleanup_conversation(1, key)
        with get_db() as db:
            tenant = db.get(OSTenant, tenant_id)
            if tenant:
                db.delete(tenant)
                db.commit()
