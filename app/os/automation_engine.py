"""Tenant-scoped event workflow engine for Commerce OS v4.

Rules are deliberately conservative:
- suggest creates a draft action proposal.
- approval creates an approval-required proposal.
- auto_safe may enqueue only known safe background tasks.
External marketplace/supplier mutations never bypass Approval/Outbox.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.automation_models import OSAIActionProposal, OSAutomationRule, OSAutomationRun
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.plans import require_feature, require_resource_capacity
from app.os.schema import ensure_os_schema
from app.os.tasks import TASK_DEFAULT_QUEUES, enqueue_task


_DANGEROUS_TASK_TYPES = {"listing_publish", "supplier_order", "marketplace_command"}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))


def _loads(value: str, default: Any) -> Any:
    try:
        parsed = json.loads(value or "")
        return parsed if parsed is not None else default
    except Exception:
        return default


def _lookup(facts: dict[str, Any], path: str) -> Any:
    current: Any = facts
    for token in str(path or "").split("."):
        if not token:
            continue
        if not isinstance(current, dict) or token not in current:
            return None
        current = current[token]
    return current


def _condition_matches(condition: dict[str, Any], facts: dict[str, Any]) -> bool:
    actual = _lookup(facts, str(condition.get("field") or ""))
    expected = condition.get("value")
    op = str(condition.get("op") or "eq").lower()

    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "gt":
        return actual is not None and actual > expected
    if op == "gte":
        return actual is not None and actual >= expected
    if op == "lt":
        return actual is not None and actual < expected
    if op == "lte":
        return actual is not None and actual <= expected
    if op == "in":
        return actual in (expected or [])
    if op == "not_in":
        return actual not in (expected or [])
    if op == "truthy":
        return bool(actual)
    if op == "falsy":
        return not bool(actual)
    if op == "is_null":
        return actual is None
    if op == "not_null":
        return actual is not None
    raise ValueError(f"지원하지 않는 workflow condition operator: {op}")


def _rule_matches(rule: OSAutomationRule, event_type: str, facts: dict[str, Any]) -> bool:
    if not rule.enabled or str(rule.trigger_type) != str(event_type):
        return False
    conditions = _loads(rule.conditions_json, [])
    if not isinstance(conditions, list):
        return False
    return all(
        _condition_matches(condition, facts)
        for condition in conditions
        if isinstance(condition, dict)
    )


def list_automation_rules(tenant_id: int = DEFAULT_TENANT_ID) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAutomationRule)
            .filter(OSAutomationRule.tenant_id == int(tenant_id))
            .order_by(OSAutomationRule.priority.asc(), OSAutomationRule.id.asc())
            .all()
        )
        return [{
            "id": int(row.id),
            "name": row.name,
            "description": row.description,
            "trigger_type": row.trigger_type,
            "conditions": _loads(row.conditions_json, []),
            "actions": _loads(row.actions_json, []),
            "risk_mode": row.risk_mode,
            "enabled": bool(row.enabled),
            "priority": int(row.priority or 100),
            "trigger_count": int(row.trigger_count or 0),
            "last_triggered_at": row.last_triggered_at,
            "last_result": _loads(row.last_result_json, {}),
            "updated_at": row.updated_at,
        } for row in rows]


def save_automation_rule(
    *,
    tenant_id: int,
    name: str,
    trigger_type: str,
    conditions: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    description: str = "",
    risk_mode: str = "approval",
    enabled: bool = True,
    priority: int = 100,
    rule_id: int | None = None,
) -> dict[str, Any]:
    ensure_os_schema()
    require_feature(tenant_id, "workflow")
    if not rule_id:
        require_resource_capacity(tenant_id, "workflow_rules", additional=1)

    mode = str(risk_mode or "approval").lower()
    if mode not in {"suggest", "approval", "auto_safe"}:
        raise ValueError("risk_mode은 suggest/approval/auto_safe 중 하나여야 합니다.")
    if not str(name or "").strip() or not str(trigger_type or "").strip():
        raise ValueError("workflow 이름과 trigger_type이 필요합니다.")
    if not isinstance(conditions, list) or not isinstance(actions, list):
        raise ValueError("conditions/actions는 배열이어야 합니다.")

    with get_db() as db:
        row = None
        if rule_id:
            row = db.query(OSAutomationRule).filter(
                OSAutomationRule.id == int(rule_id),
                OSAutomationRule.tenant_id == int(tenant_id),
            ).first()
            if row is None:
                raise LookupError("workflow rule not found")
        if row is None:
            row = OSAutomationRule(tenant_id=int(tenant_id))
            db.add(row)

        row.name = str(name).strip()[:180]
        row.description = str(description or "")[:500]
        row.trigger_type = str(trigger_type).strip()[:120]
        row.conditions_json = _dumps(conditions)
        row.actions_json = _dumps(actions)
        row.risk_mode = mode
        row.enabled = bool(enabled)
        row.priority = max(0, min(int(priority), 10000))
        db.commit()
        db.refresh(row)
        return {"ok": True, "rule_id": int(row.id), "enabled": bool(row.enabled)}


def set_automation_rule_enabled(tenant_id: int, rule_id: int, enabled: bool) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        row = db.query(OSAutomationRule).filter(
            OSAutomationRule.id == int(rule_id),
            OSAutomationRule.tenant_id == int(tenant_id),
        ).first()
        if row is None:
            raise LookupError("workflow rule not found")
        row.enabled = bool(enabled)
        db.commit()
        return {"ok": True, "rule_id": int(row.id), "enabled": bool(row.enabled)}


def _proposal_key(rule_id: int, event_type: str, facts: dict[str, Any], action_index: int) -> str:
    raw = _dumps({
        "rule_id": int(rule_id),
        "event_type": str(event_type),
        "facts": facts,
        "action_index": int(action_index),
    })
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"workflow:{rule_id}:{digest}"


def _stage_proposal(
    *,
    tenant_id: int,
    rule: OSAutomationRule,
    event_type: str,
    facts: dict[str, Any],
    action: dict[str, Any],
    action_index: int,
    status: str,
) -> dict[str, Any]:
    key = _proposal_key(rule.id, event_type, facts, action_index)
    with get_db() as db:
        row = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.tenant_id == int(tenant_id),
            OSAIActionProposal.proposal_key == key,
        ).first()
        if row is None:
            row = OSAIActionProposal(
                tenant_id=int(tenant_id),
                proposal_key=key,
                source="workflow",
                title=str(action.get("title") or rule.name)[:240],
                summary=str(action.get("summary") or rule.description or "")[:4000],
                action_type=str(
                    action.get("action_type")
                    or action.get("task_type")
                    or action.get("type")
                    or ""
                )[:120],
                payload_json=_dumps(action.get("payload") or {}),
                evidence_json=_dumps({
                    "rule_id": int(rule.id),
                    "event_type": event_type,
                    "facts": facts,
                }),
                risk_level=str(action.get("risk_level") or "medium")[:30],
                status=status,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        proposal_id = int(row.id)
        proposal_key = row.proposal_key
        proposal_status = row.status
        proposal_action_type = row.action_type

    approval_id = None
    approval_error = ""
    if proposal_status == "approval_required":
        from app.os.proposal_approval import SUPPORTED_PROPOSAL_ACTIONS, ensure_proposal_approval
        if proposal_action_type in SUPPORTED_PROPOSAL_ACTIONS:
            try:
                approval = ensure_proposal_approval(
                    tenant_id=int(tenant_id),
                    proposal_id=proposal_id,
                    requested_by="workflow",
                )
                approval_id = int(approval["approval_id"])
            except Exception as exc:
                approval_error = f"{type(exc).__name__}: {exc}"

    return {
        "proposal_id": proposal_id,
        "proposal_key": proposal_key,
        "status": proposal_status,
        "action_type": proposal_action_type,
        "approval_id": approval_id,
        "approval_error": approval_error,
    }


def process_automation_event(
    *,
    tenant_id: int,
    event_type: str,
    facts: dict[str, Any],
    source_event_id: str = "",
) -> dict[str, Any]:
    """Evaluate an event, journal each matched rule, and execute only safe actions."""
    ensure_os_schema()
    tid = int(tenant_id)
    event_code = str(event_type or "").strip()
    source_id = str(source_event_id or "")

    with get_db() as db:
        rules = (
            db.query(OSAutomationRule)
            .filter(
                OSAutomationRule.tenant_id == tid,
                OSAutomationRule.enabled.is_(True),
                OSAutomationRule.trigger_type == event_code,
            )
            .order_by(OSAutomationRule.priority.asc(), OSAutomationRule.id.asc())
            .all()
        )
        matched = [row for row in rules if _rule_matches(row, event_code, facts)]
        rule_snapshots = [{
            "id": int(row.id),
            "risk_mode": row.risk_mode,
            "actions": _loads(row.actions_json, []),
            "name": row.name,
            "description": row.description,
        } for row in matched]

    results: list[dict[str, Any]] = []
    for snapshot in rule_snapshots:
        rule_id = int(snapshot["id"])
        mode = str(snapshot["risk_mode"])
        actions = snapshot["actions"] if isinstance(snapshot["actions"], list) else []

        with get_db() as db:
            run = OSAutomationRun(
                tenant_id=tid,
                rule_id=rule_id,
                rule_name=str(snapshot["name"] or ""),
                event_type=event_code,
                source_event_id=source_id,
                facts_json=_dumps(facts or {}),
                status="running",
                action_count=0,
                result_json="{}",
                error="",
                started_at=datetime.utcnow(),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            run_id = int(run.id)

        rule_result: dict[str, Any] = {
            "run_id": run_id,
            "rule_id": rule_id,
            "rule_name": snapshot["name"],
            "mode": mode,
            "actions": [],
        }
        run_status = "succeeded"
        run_error = ""

        try:
            with get_db() as db:
                rule = db.query(OSAutomationRule).filter_by(id=rule_id, tenant_id=tid).first()
                if rule is None:
                    raise LookupError("workflow rule disappeared during execution")

                for index, action in enumerate(actions):
                    if not isinstance(action, dict):
                        continue
                    action_type = str(action.get("type") or "proposal")
                    task_type = str(action.get("task_type") or "")
                    payload = action.get("payload") if isinstance(action.get("payload"), dict) else {}

                    if (
                        mode == "auto_safe"
                        and action_type == "task"
                        and task_type in TASK_DEFAULT_QUEUES
                        and task_type not in _DANGEROUS_TASK_TYPES
                    ):
                        action_result = enqueue_task(
                            task_type,
                            payload,
                            queue_name="auto",
                            dedupe_key=(
                                f"workflow:{rule_id}:{event_code}:{index}:"
                                f"{hashlib.sha1(_dumps(facts).encode()).hexdigest()[:16]}"
                            ),
                        )
                        rule_result["actions"].append({
                            "kind": "task",
                            "task_type": task_type,
                            "result": action_result,
                        })
                        if not action_result.get("ok"):
                            run_status = "partial"
                            run_error = str(action_result.get("error") or "safe task enqueue failed")
                    else:
                        proposal = _stage_proposal(
                            tenant_id=tid,
                            rule=rule,
                            event_type=event_code,
                            facts=facts,
                            action=action,
                            action_index=index,
                            status="draft" if mode == "suggest" else "approval_required",
                        )
                        rule_result["actions"].append({"kind": "proposal", **proposal})
                        if proposal.get("approval_error"):
                            run_status = "partial"
                            run_error = str(proposal["approval_error"])

                rule.trigger_count = int(rule.trigger_count or 0) + 1
                rule.last_triggered_at = datetime.utcnow()
                rule.last_result_json = _dumps(rule_result)
                db.commit()
        except Exception as exc:
            run_status = "failed"
            run_error = f"{type(exc).__name__}: {exc}"
            rule_result["error"] = run_error

        with get_db() as db:
            run = db.get(OSAutomationRun, run_id)
            if run:
                run.status = run_status
                run.action_count = len(rule_result["actions"])
                run.result_json = _dumps(rule_result)
                run.error = run_error[:4000]
                run.finished_at = datetime.utcnow()
                db.commit()

        results.append({**rule_result, "status": run_status})
        if run_status == "failed":
            raise RuntimeError(run_error)

    return {
        "ok": True,
        "event_type": event_code,
        "source_event_id": source_id,
        "matched_rules": len(results),
        "results": results,
    }


def list_automation_runs(
    tenant_id: int,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAutomationRun)
            .filter(OSAutomationRun.tenant_id == int(tenant_id))
            .order_by(OSAutomationRun.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "rule_id": int(row.rule_id) if row.rule_id is not None else None,
            "rule_name": row.rule_name,
            "event_type": row.event_type,
            "source_event_id": row.source_event_id,
            "status": row.status,
            "action_count": int(row.action_count or 0),
            "facts": _loads(row.facts_json, {}),
            "result": _loads(row.result_json, {}),
            "error": row.error,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        } for row in rows]

def list_ai_action_proposals(
    tenant_id: int,
    *,
    statuses: tuple[str, ...] = ("draft", "approval_required", "approved"),
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAIActionProposal)
            .filter(
                OSAIActionProposal.tenant_id == int(tenant_id),
                OSAIActionProposal.status.in_(list(statuses)),
            )
            .order_by(OSAIActionProposal.created_at.desc(), OSAIActionProposal.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "proposal_key": row.proposal_key,
            "source": row.source,
            "title": row.title,
            "summary": row.summary,
            "action_type": row.action_type,
            "payload": _loads(row.payload_json, {}),
            "evidence": _loads(row.evidence_json, {}),
            "risk_level": row.risk_level,
            "status": row.status,
            "created_at": row.created_at,
        } for row in rows]


def create_ai_action_proposal(
    *,
    tenant_id: int,
    proposal_key: str,
    source: str,
    title: str,
    summary: str,
    action_type: str,
    payload: dict[str, Any],
    evidence: dict[str, Any] | None = None,
    risk_level: str = "medium",
    status: str = "approval_required",
) -> dict[str, Any]:
    """Create or reuse one durable AI/agent action proposal.

    Proposals are plans only. They never execute marketplace/supplier mutations.
    """
    ensure_os_schema()
    allowed_statuses = {
        "draft", "approval_required", "approved", "executed", "dismissed", "expired"
    }
    normalized_status = str(status or "approval_required")
    if normalized_status not in allowed_statuses:
        raise ValueError(f"지원하지 않는 proposal status: {normalized_status}")

    key = str(proposal_key or "").strip()
    if not key:
        raise ValueError("proposal_key is required")

    with get_db() as db:
        row = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.tenant_id == int(tenant_id),
            OSAIActionProposal.proposal_key == key,
        ).first()
        if row is None:
            row = OSAIActionProposal(
                tenant_id=int(tenant_id),
                proposal_key=key[:200],
                source=str(source or "agent")[:80],
                title=str(title or "")[:240],
                summary=str(summary or ""),
                action_type=str(action_type or "")[:120],
                payload_json=_dumps(payload or {}),
                evidence_json=_dumps(evidence or {}),
                risk_level=str(risk_level or "medium")[:30],
                status=normalized_status,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        result = {
            "id": int(row.id),
            "proposal_key": row.proposal_key,
            "source": row.source,
            "title": row.title,
            "summary": row.summary,
            "action_type": row.action_type,
            "payload": _loads(row.payload_json, {}),
            "evidence": _loads(row.evidence_json, {}),
            "risk_level": row.risk_level,
            "status": row.status,
            "created_at": row.created_at,
        }

    if result["status"] == "approval_required":
        from app.os.proposal_approval import SUPPORTED_PROPOSAL_ACTIONS, ensure_proposal_approval
        if result["action_type"] in SUPPORTED_PROPOSAL_ACTIONS:
            try:
                approval = ensure_proposal_approval(
                    tenant_id=int(tenant_id),
                    proposal_id=int(result["id"]),
                    requested_by=str(source or "agent"),
                )
                result["approval_id"] = int(approval["approval_id"])
                result["approval_status"] = str(approval["approval_status"])
            except Exception as exc:
                result["approval_error"] = f"{type(exc).__name__}: {exc}"
    return result
