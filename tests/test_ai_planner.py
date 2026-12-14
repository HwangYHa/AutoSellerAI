from __future__ import annotations

from app.os.ai_planner import (
    ALLOWED_INTENTS,
    DeterministicPlanner,
    plan_operations_query,
)


def test_deterministic_planner_uses_previous_intent_for_followup_limit():
    planner = DeterministicPlanner()
    decision = planner.plan(
        query="그중 3개만 보여줘",
        history=[],
        previous_intent="negative_margin",
    )
    assert decision.intent == "negative_margin"
    assert decision.used_context is True
    assert decision.requested_limit == 3
    assert decision.provider == "deterministic"


def test_deterministic_planner_never_emits_unknown_intent():
    planner = DeterministicPlanner()
    for query in (
        "역마진 보여줘",
        "재고 위험",
        "순이익 알려줘",
        "승인 대기",
        "완전히 모르는 자유 질문",
    ):
        decision = planner.plan(query=query, history=[], previous_intent="")
        assert decision.intent in ALLOWED_INTENTS


def test_external_planner_failure_falls_back_to_local_rules(monkeypatch):
    class BrokenPlanner:
        provider = "broken"

        def plan(self, **kwargs):
            raise RuntimeError("simulated planner outage")

    monkeypatch.setattr(
        "app.os.ai_planner.planner_for_runtime",
        lambda: BrokenPlanner(),
    )
    decision = plan_operations_query(
        query="재고 위험 상품 보여줘",
        history=[],
        previous_intent="",
    )
    assert decision.intent == "inventory_risk"
    assert decision.provider == "deterministic"
    assert "simulated planner outage" in decision.fallback_reason
