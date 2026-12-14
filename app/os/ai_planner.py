"""Validated planner abstraction for the Commerce OS Operations Agent.

The planner may classify a user request, but it cannot execute SQL, call marketplace
APIs or invent action payloads. Execution remains in deterministic Commerce OS
read models and approval-bound proposal services.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol

from app.config import get_settings


ALLOWED_INTENTS = frozenset({
    "roadmap",
    "price_proposal",
    "negative_margin",
    "below_target_margin",
    "inventory_risk",
    "profit",
    "failed_jobs",
    "pending_approvals",
    "outbox_attention",
    "overview",
})

_CONTEXT_FOLLOWUPS = (
    "그중", "그 중", "그거", "그것", "그 상품", "그 목록", "그걸",
    "위에서", "방금", "다시", "더 보여", "몇 개", "몇개", "상위", "하위",
)


@dataclass(frozen=True)
class PlannerDecision:
    intent: str
    provider: str
    confidence: float
    explanation: str = ""
    used_context: bool = False
    requested_limit: int | None = None
    fallback_reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "provider": self.provider,
            "confidence": round(max(0.0, min(float(self.confidence), 1.0)), 3),
            "explanation": self.explanation,
            "used_context": self.used_context,
            "requested_limit": self.requested_limit,
            "fallback_reason": self.fallback_reason,
        }


class OperationsPlanner(Protocol):
    provider: str

    def plan(
        self,
        *,
        query: str,
        history: list[dict[str, str]],
        previous_intent: str = "",
    ) -> PlannerDecision: ...


def normalize_query(query: str) -> str:
    return re.sub(r"\s+", " ", str(query or "").strip().lower())


def _requested_limit(query: str) -> int | None:
    matches = re.findall(r"(?<!\d)(\d{1,2})\s*(?:개|건|개만|건만)", str(query or ""))
    if not matches:
        return None
    return max(1, min(int(matches[-1]), 50))


def deterministic_intent(query: str, *, previous_intent: str = "") -> tuple[str, bool]:
    q = normalize_query(query)

    if any(token in q for token in ("진행률", "로드맵", "남은 작업", "개발 진행", "개발률")):
        return "roadmap", False

    if any(
        token in q
        for token in (
            "가격 변경안", "가격 조정안", "권장가 만들어", "가격 제안",
            "판매가 변경", "가격 올려", "가격 내려", "가격 수정안",
        )
    ):
        return "price_proposal", False

    if any(token in q for token in ("역마진", "적자 상품", "마이너스 마진", "손해 상품")):
        return "negative_margin", False

    if "마진" in q and any(token in q for token in ("미달", "낮", "위험", "부족", "목표")):
        return "below_target_margin", False

    if any(token in q for token in ("품절", "저재고", "재고 위험", "재고 미확인", "재고 문제")):
        return "inventory_risk", False

    if any(token in q for token in ("순이익", "실손익", "실제 이익", "정산", "손익")):
        return "profit", False

    if any(token in q for token in ("실패 작업", "오류 작업", "failed job", "실패 task", "실패 태스크")):
        return "failed_jobs", False

    if any(token in q for token in ("승인 대기", "승인할", "approval")):
        return "pending_approvals", False

    if any(token in q for token in ("outbox", "dead letter", "재시도 command", "전송 실패")):
        return "outbox_attention", False

    if any(token in q for token in ("전체 현황", "운영 현황", "상태 알려", "문제 있어", "이상 있어")):
        return "overview", False

    previous = str(previous_intent or "")
    if previous in ALLOWED_INTENTS and any(token in q for token in _CONTEXT_FOLLOWUPS):
        return previous, True

    if previous in ALLOWED_INTENTS and len(q) <= 16 and _requested_limit(q) is not None:
        return previous, True

    return "overview", False


class DeterministicPlanner:
    provider = "deterministic"

    def plan(
        self,
        *,
        query: str,
        history: list[dict[str, str]],
        previous_intent: str = "",
    ) -> PlannerDecision:
        _ = history
        intent, used_context = deterministic_intent(
            query,
            previous_intent=previous_intent,
        )
        return PlannerDecision(
            intent=intent,
            provider=self.provider,
            confidence=0.99 if intent != "overview" else 0.75,
            explanation="검증된 로컬 규칙으로 운영 intent를 분류했습니다.",
            used_context=used_context,
            requested_limit=_requested_limit(query),
        )


def _extract_json(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    fence = chr(96) * 3
    if raw.startswith(fence):
        raw = re.sub(r"^.{3}(?:json)?\s*", "", raw, count=1, flags=re.IGNORECASE)
        if raw.endswith(fence):
            raw = raw[:-3].strip()
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
        if not match:
            return {}
        try:
            parsed = json.loads(match.group(0))
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}


class ClaudePlanner:
    provider = "claude"

    def plan(
        self,
        *,
        query: str,
        history: list[dict[str, str]],
        previous_intent: str = "",
    ) -> PlannerDecision:
        settings = get_settings()
        api_key = str(settings.claude_api_key or "").strip()
        if not api_key:
            raise RuntimeError("CLAUDE_API_KEY가 설정되지 않았습니다.")

        import anthropic

        safe_history = [
            {
                "role": str(row.get("role") or "")[:20],
                "content": str(row.get("content") or "")[:1200],
                "intent": str(row.get("intent") or "")[:80],
            }
            for row in history[-8:]
        ]
        allowed = ", ".join(sorted(ALLOWED_INTENTS))
        system = (
            "You are a classification planner for an ecommerce operations console. "
            "You NEVER execute actions, write SQL, create API payloads, or invent facts. "
            "Choose exactly one allowed intent from this list: " + allowed + ". "
            "Use conversation context only to resolve follow-up references. "
            "Return JSON only with keys intent, confidence, explanation, requested_limit. "
            "requested_limit must be null or integer 1..50. "
            "If uncertain choose overview."
        )
        user_payload = json.dumps(
            {
                "previous_intent": previous_intent,
                "recent_history": safe_history,
                "current_query": str(query or "")[:4000],
            },
            ensure_ascii=False,
        )

        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=str(settings.claude_model_light or settings.claude_model),
            max_tokens=220,
            temperature=0,
            system=system,
            messages=[{"role": "user", "content": user_payload}],
        )
        response_text = "".join(
            str(getattr(block, "text", "") or "")
            for block in response.content
        )
        data = _extract_json(response_text)
        intent = str(data.get("intent") or "").strip()
        if intent not in ALLOWED_INTENTS:
            raise ValueError(f"LLM planner가 허용되지 않은 intent를 반환했습니다: {intent}")

        try:
            confidence = float(data.get("confidence", 0.5))
        except Exception:
            confidence = 0.5

        requested = data.get("requested_limit")
        try:
            requested_limit = (
                max(1, min(int(requested), 50))
                if requested not in (None, "")
                else _requested_limit(query)
            )
        except Exception:
            requested_limit = _requested_limit(query)

        used_context = bool(
            previous_intent
            and (
                intent == previous_intent
                or any(token in normalize_query(query) for token in _CONTEXT_FOLLOWUPS)
            )
        )
        return PlannerDecision(
            intent=intent,
            provider=self.provider,
            confidence=max(0.0, min(confidence, 1.0)),
            explanation=str(data.get("explanation") or "")[:300],
            used_context=used_context,
            requested_limit=requested_limit,
        )


def planner_for_runtime() -> OperationsPlanner:
    settings = get_settings()
    provider = str(settings.operations_agent_planner_provider or "deterministic").strip().lower()
    if provider == "claude":
        return ClaudePlanner()
    if provider == "auto":
        if str(settings.claude_api_key or "").strip():
            return ClaudePlanner()
        return DeterministicPlanner()
    return DeterministicPlanner()


def plan_operations_query(
    *,
    query: str,
    history: list[dict[str, str]] | None = None,
    previous_intent: str = "",
) -> PlannerDecision:
    """Plan safely; any external planner failure falls back to local rules."""
    rows = history or []
    planner = planner_for_runtime()
    try:
        decision = planner.plan(
            query=query,
            history=rows,
            previous_intent=previous_intent,
        )
        if decision.intent not in ALLOWED_INTENTS:
            raise ValueError("planner intent validation failed")
        return decision
    except Exception as exc:
        fallback = DeterministicPlanner().plan(
            query=query,
            history=rows,
            previous_intent=previous_intent,
        )
        return PlannerDecision(
            intent=fallback.intent,
            provider="deterministic",
            confidence=fallback.confidence,
            explanation=fallback.explanation,
            used_context=fallback.used_context,
            requested_limit=fallback.requested_limit,
            fallback_reason=f"{type(exc).__name__}: {exc}"[:300],
        )
