"""Grounded natural-language operations agent for Commerce OS v4.

This v1 agent intentionally uses deterministic intent routing over canonical read
models. It never lets free-form language directly execute external side effects.
Action-oriented requests create durable approval-required proposals instead.
"""
from __future__ import annotations

import re
from typing import Any

from app.os.ai_conversation import get_or_create_conversation, recent_history, record_turn
from app.os.ai_planner import ALLOWED_INTENTS, deterministic_intent, plan_operations_query
from app.os.automation_engine import create_ai_action_proposal
from app.os.control_center_read_model import ai_operations_board
from app.os.live_ops_read_model import inventory_board, pricing_board, settlement_board
from app.os.read_model_v4 import approvals, jobs, outbox_events
from app.os.roadmap import get_roadmap
from app.os.schema import ensure_os_schema


def _normalize(query: str) -> str:
    return re.sub(r"\s+", " ", str(query or "").strip().lower())


def _detect_intent(query: str) -> str:
    return deterministic_intent(query)[0]


def _limit(value: int) -> int:
    return max(1, min(int(value or 20), 50))


def _price_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "listing_id": row["listing_id"],
        "product_id": row["product_id"],
        "sku": row["sku"],
        "product_name": row["product_name"],
        "platform": row["platform"],
        "external_product_id": row["external_product_id"],
        "current_price_krw": row["sale_price_krw"],
        "recommended_price_krw": row["recommended_price_krw"],
        "estimated_margin_rate": row["estimated_margin_rate"],
        "risk": row["risk"],
    }


def _inventory_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "product_id": row["product_id"],
        "sku": row["sku"],
        "product_name": row["product_name"],
        "stock": row["observed_stock"],
        "sellable_stock": row["sellable_stock"],
        "risk": row["risk"],
        "auto_sold_out": row["auto_sold_out"],
        "active_listing_count": row["active_listing_count"],
    }


def query_operations_agent(
    *,
    tenant_id: int,
    query: str,
    limit: int = 20,
    allow_actions: bool = True,
    intent_override: str = "",
) -> dict[str, Any]:
    """Answer one grounded operations question or create safe action proposals."""
    ensure_os_schema()
    tid = int(tenant_id)
    text = str(query or "").strip()
    if not text:
        raise ValueError("질문을 입력해주세요.")

    intent = str(intent_override or "").strip() or _detect_intent(text)
    if intent not in ALLOWED_INTENTS:
        raise ValueError(f"지원하지 않는 Operations Agent intent입니다: {intent}")
    row_limit = _limit(limit)

    if intent == "roadmap":
        roadmap = get_roadmap()
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": (
                f"현재 가중 개발 진행률은 {roadmap['overall_percent']:.1f}%입니다. "
                f"{roadmap['completed_phases']}/{roadmap['phase_count']}개 단계가 완료 상태이며, "
                f"다음 우선 작업은 {roadmap['next_tasks'][0]['task'] if roadmap['next_tasks'] else '없음'}입니다."
            ),
            "rows": roadmap["next_tasks"][:row_limit],
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["engineering_roadmap"],
        }

    if intent in {"negative_margin", "below_target_margin", "price_proposal"}:
        if intent == "price_proposal" and not allow_actions:
            raise PermissionError("가격 변경 Proposal 생성은 operator 이상 권한이 필요합니다.")
        board = pricing_board(tid, limit=500)
        if intent == "negative_margin":
            selected = [row for row in board["items"] if row["risk"] == "NEGATIVE"][:row_limit]
            return {
                "ok": True,
                "intent": intent,
                "query": text,
                "answer": f"역마진 Listing {len(selected)}건을 찾았습니다.",
                "rows": [_price_row(row) for row in selected],
                "proposals": [],
                "requires_approval": False,
                "grounded_on": ["os_products", "os_listings", "os_supplier_offers"],
            }

        if intent == "below_target_margin":
            selected = [
                row for row in board["items"]
                if row["risk"] in {"NEGATIVE", "BELOW_TARGET"}
            ][:row_limit]
            return {
                "ok": True,
                "intent": intent,
                "query": text,
                "answer": (
                    f"목표 마진 미달/역마진 Listing {len(selected)}건을 찾았습니다. "
                    "현재 수수료는 v4 tenant별 실제 수수료 전환 전 fallback 추정치가 포함됩니다."
                ),
                "rows": [_price_row(row) for row in selected],
                "proposals": [],
                "requires_approval": False,
                "grounded_on": ["os_products", "os_listings", "os_supplier_offers"],
            }

        candidates = [
            row for row in board["items"]
            if row["risk"] in {"NEGATIVE", "BELOW_TARGET"}
            and int(row["recommended_price_krw"] or 0) > 0
            and int(row["recommended_price_krw"] or 0) != int(row["sale_price_krw"] or 0)
            and str(row["external_product_id"] or "")
        ][:row_limit]

        proposals: list[dict[str, Any]] = []
        for row in candidates:
            recommended = int(row["recommended_price_krw"])
            proposal = create_ai_action_proposal(
                tenant_id=tid,
                proposal_key=f"agent:price:{row['listing_id']}:{recommended}",
                source="operations-agent",
                title=f"{row['product_name']} 판매가 변경 검토",
                summary=(
                    f"{row['platform']} 현재가 {int(row['sale_price_krw']):,}원 → "
                    f"권장가 {recommended:,}원. 위험등급 {row['risk']}."
                ),
                action_type="marketplace.price.update",
                payload={
                    "listing_id": int(row["listing_id"]),
                    "product_id": int(row["product_id"]),
                    "platform": str(row["platform"]),
                    "external_product_id": str(row["external_product_id"]),
                    "price_krw": recommended,
                    "current_price_krw": int(row["sale_price_krw"]),
                },
                evidence={
                    "risk": row["risk"],
                    "estimated_margin_rate": row["estimated_margin_rate"],
                    "target_margin_rate": row["target_margin_rate"],
                    "supply_price_krw": row["supply_price_krw"],
                    "supplier_shipping_krw": row["supplier_shipping_krw"],
                    "estimated_fee_rate": row["estimated_fee_rate"],
                    "fee_estimated": True,
                    "original_query": text,
                },
                risk_level="high",
                status="approval_required",
            )
            proposals.append(proposal)

        unsupported_delta = bool(re.search(r"\d+(?:\.\d+)?\s*%.*(?:오른|상승|증가)", text))
        note = (
            " 공급가 변동률의 과거 시계열 필터는 아직 v1 Agent에 없어서, "
            "현재 원가와 마진 위험을 기준으로 제안을 만들었습니다."
            if unsupported_delta else ""
        )
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": (
                f"가격 변경 제안 {len(proposals)}건을 만들었습니다. "
                "외부 판매가는 변경하지 않았고 모두 승인 대기 Proposal입니다." + note
            ),
            "rows": [_price_row(row) for row in candidates],
            "proposals": proposals,
            "requires_approval": bool(proposals),
            "grounded_on": ["os_products", "os_listings", "os_supplier_offers", "os_ai_action_proposals"],
        }

    if intent == "inventory_risk":
        board = inventory_board(tid, limit=500)
        selected = [
            row for row in board["items"]
            if row["risk"] in {"SOLD_OUT", "LOW", "UNKNOWN", "STALE"}
        ][:row_limit]
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": f"재고 주의 상품 {len(selected)}건을 찾았습니다.",
            "rows": [_inventory_row(row) for row in selected],
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["os_products", "os_supplier_offers", "os_inventory_automation_states"],
        }

    if intent == "profit":
        board = settlement_board(tid, limit=500)
        m = board["metrics"]
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": (
                f"정산 원장 기준 매출 {int(m['gross_revenue_krw']):,}원, "
                f"기록 총비용 {int(m['total_cost_krw']):,}원, "
                f"기록 순이익 {int(m['net_profit_krw']):,}원입니다. "
                f"이 중 Truth Gate를 통과한 확정 순이익은 "
                f"{int(m['confirmed_net_profit_krw']):,}원 "
                f"({int(m['finalized_lines'])}건)이며, "
                f"기록 기준 마진율은 {float(m['margin_rate']) * 100:.1f}%입니다."
            ),
            "rows": board["items"][:row_limit],
            "proposals": [],
            "requires_approval": False,
            "grounded_on": [
                "os_settlement_lines",
                "os_settlement_entries",
                "os_sales_order_items",
                "os_sales_orders",
            ],
        }

    if intent == "failed_jobs":
        rows = [
            row for row in jobs(tid, limit=500)
            if row["status"] in {"failed", "orphaned"}
        ][:row_limit]
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": f"실패/고아 작업 {len(rows)}건을 찾았습니다.",
            "rows": rows,
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["os_background_tasks"],
        }

    if intent == "pending_approvals":
        rows = approvals(tid, limit=row_limit)
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": f"승인 대기 {len(rows)}건입니다.",
            "rows": rows,
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["os_approval_requests"],
        }

    if intent == "outbox_attention":
        rows = [
            row for row in outbox_events(tid, limit=500)
            if row["status"] in {"retry", "dead"}
        ][:row_limit]
        return {
            "ok": True,
            "intent": intent,
            "query": text,
            "answer": f"재시도/Dead Letter Outbox {len(rows)}건을 찾았습니다.",
            "rows": rows,
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["os_outbox_events"],
        }

    board = ai_operations_board(tid)
    critical = int(board["metrics"]["critical"])
    warnings = int(board["metrics"]["warnings"])
    return {
        "ok": True,
        "intent": "overview",
        "query": text,
        "answer": (
            f"현재 운영 인사이트는 Critical {critical}건, Warning {warnings}건이며, "
            f"승인 대기 {int(board['metrics']['pending_approvals'])}건, "
            f"실패 Task {int(board['metrics']['failed_tasks'])}건입니다."
        ),
        "rows": board["insights"][:row_limit],
        "proposals": board["proposals"][:row_limit],
        "requires_approval": any(
            row.get("status") == "approval_required"
            for row in board["proposals"][:row_limit]
        ),
        "grounded_on": ["inventory_board", "pricing_board", "settlement_board", "operations_health"],
    }



def query_operations_conversation(
    *,
    tenant_id: int,
    query: str,
    conversation_id: str = "",
    user_id: int | None = None,
    limit: int = 20,
    allow_actions: bool = True,
) -> dict[str, Any]:
    """Plan one turn with context, then execute only deterministic Commerce OS intents."""
    tid = int(tenant_id)
    text = str(query or "").strip()
    if not text:
        raise ValueError("질문을 입력해주세요.")

    conversation = get_or_create_conversation(
        tenant_id=tid,
        conversation_key=str(conversation_id or ""),
        user_id=user_id,
        first_query=text,
    )
    history = recent_history(
        tenant_id=tid,
        conversation_id=int(conversation["id"]),
    )
    planner_history = [{
        "role": str(row.get("role") or ""),
        "content": str(row.get("content") or ""),
        "intent": str(row.get("intent") or ""),
    } for row in history]

    decision = plan_operations_query(
        query=text,
        history=planner_history,
        previous_intent=str(conversation.get("last_intent") or ""),
    )
    effective_limit = decision.requested_limit or limit
    result = query_operations_agent(
        tenant_id=tid,
        query=text,
        limit=effective_limit,
        allow_actions=allow_actions,
        intent_override=decision.intent,
    )

    record_turn(
        tenant_id=tid,
        conversation_id=int(conversation["id"]),
        query=text,
        answer=str(result.get("answer") or ""),
        intent=decision.intent,
        planner_provider=decision.provider,
        result=result,
    )
    updated_history = recent_history(
        tenant_id=tid,
        conversation_id=int(conversation["id"]),
        limit=6,
    )
    return {
        **result,
        "conversation_id": str(conversation["conversation_key"]),
        "planner": decision.as_dict(),
        "history": [{
            "role": row["role"],
            "content": row["content"],
            "intent": row["intent"],
        } for row in updated_history],
    }
