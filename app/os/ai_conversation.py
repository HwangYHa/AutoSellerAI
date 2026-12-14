"""Persistence helpers for tenant-scoped Operations Agent conversations."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import uuid4

from app.config import get_settings
from app.db import get_db
from app.os.automation_models import OSAgentConversation, OSAgentMessage
from app.os.schema import ensure_os_schema


def _loads(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def get_or_create_conversation(
    *,
    tenant_id: int,
    conversation_key: str = "",
    user_id: int | None = None,
    first_query: str = "",
) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    key = str(conversation_key or "").strip()

    with get_db() as db:
        row = None
        if key:
            row = db.query(OSAgentConversation).filter(
                OSAgentConversation.tenant_id == tid,
                OSAgentConversation.conversation_key == key,
                OSAgentConversation.status == "active",
            ).first()
            if row is None:
                raise LookupError("Operations Agent 대화 세션을 찾을 수 없습니다.")
            if (
                user_id is not None
                and row.user_id is not None
                and int(row.user_id) != int(user_id)
            ):
                raise PermissionError("다른 사용자의 Operations Agent 대화에는 접근할 수 없습니다.")
        else:
            row = OSAgentConversation(
                tenant_id=tid,
                user_id=int(user_id) if user_id is not None else None,
                conversation_key=uuid4().hex,
                title=str(first_query or "Operations Agent")[:180],
                status="active",
                last_intent="",
                planner_provider="deterministic",
            )
            db.add(row)
            db.commit()
            db.refresh(row)

        return {
            "id": int(row.id),
            "tenant_id": int(row.tenant_id),
            "user_id": int(row.user_id) if row.user_id is not None else None,
            "conversation_key": row.conversation_key,
            "title": row.title,
            "status": row.status,
            "last_intent": row.last_intent,
            "planner_provider": row.planner_provider,
        }


def recent_history(
    *,
    tenant_id: int,
    conversation_id: int,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    cap = max(
        2,
        min(
            int(limit or get_settings().operations_agent_history_messages or 8),
            20,
        ),
    )
    with get_db() as db:
        rows = (
            db.query(OSAgentMessage)
            .filter(
                OSAgentMessage.tenant_id == int(tenant_id),
                OSAgentMessage.conversation_id == int(conversation_id),
            )
            .order_by(OSAgentMessage.id.desc())
            .limit(cap)
            .all()
        )
        rows.reverse()
        return [{
            "id": int(row.id),
            "role": row.role,
            "content": row.content,
            "intent": row.intent,
            "planner_provider": row.planner_provider,
            "result_summary": _loads(row.result_summary_json),
            "created_at": row.created_at,
        } for row in rows]


def record_turn(
    *,
    tenant_id: int,
    conversation_id: int,
    query: str,
    answer: str,
    intent: str,
    planner_provider: str,
    result: dict[str, Any],
) -> None:
    """Persist minimal turn context, never full result rows."""
    ensure_os_schema()
    tid = int(tenant_id)
    summary = {
        "row_count": len(result.get("rows") or []),
        "proposal_ids": [
            int(row["id"])
            for row in (result.get("proposals") or [])
            if isinstance(row, dict) and row.get("id") is not None
        ][:50],
        "requires_approval": bool(result.get("requires_approval")),
        "grounded_on": [str(x) for x in (result.get("grounded_on") or [])][:20],
    }

    with get_db() as db:
        conversation = db.query(OSAgentConversation).filter(
            OSAgentConversation.id == int(conversation_id),
            OSAgentConversation.tenant_id == tid,
            OSAgentConversation.status == "active",
        ).first()
        if conversation is None:
            raise LookupError("Operations Agent 대화 세션을 찾을 수 없습니다.")

        now = datetime.utcnow()
        db.add(OSAgentMessage(
            tenant_id=tid,
            conversation_id=int(conversation.id),
            role="user",
            content=str(query or "")[:4000],
            intent=str(intent or "")[:80],
            planner_provider=str(planner_provider or "")[:40],
            result_summary_json="{}",
            created_at=now,
        ))
        db.add(OSAgentMessage(
            tenant_id=tid,
            conversation_id=int(conversation.id),
            role="assistant",
            content=str(answer or "")[:4000],
            intent=str(intent or "")[:80],
            planner_provider=str(planner_provider or "")[:40],
            result_summary_json=json.dumps(summary, ensure_ascii=False, default=str),
            created_at=now,
        ))
        conversation.last_intent = str(intent or "")[:80]
        conversation.planner_provider = str(planner_provider or "deterministic")[:40]
        conversation.updated_at = now
        db.commit()


def conversation_view(
    *,
    tenant_id: int,
    conversation_key: str,
    user_id: int | None = None,
) -> dict[str, Any]:
    conversation = get_or_create_conversation(
        tenant_id=tenant_id,
        conversation_key=conversation_key,
        user_id=user_id,
    )
    history = recent_history(
        tenant_id=tenant_id,
        conversation_id=int(conversation["id"]),
    )
    return {
        "conversation_id": conversation["conversation_key"],
        "title": conversation["title"],
        "last_intent": conversation["last_intent"],
        "planner_provider": conversation["planner_provider"],
        "history": history,
    }
