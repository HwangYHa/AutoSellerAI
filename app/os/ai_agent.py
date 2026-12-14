"""Grounded natural-language operations agent for Commerce OS v4.

This v1 agent intentionally uses deterministic intent routing over canonical read
models. It never lets free-form language directly execute external side effects.
Action-oriented requests create durable approval-required proposals instead.
"""
from __future__ import annotations

import re
from typing import Any

from app.os.automation_engine import create_ai_action_proposal
from app.os.control_center_read_model import ai_operations_board
from app.os.live_ops_read_model import inventory_board, pricing_board, settlement_board
from app.os.read_model_v4 import approvals, jobs, outbox_events
from app.os.roadmap import get_roadmap
from app.os.schema import ensure_os_schema


def _normalize(query: str) -> str:
    return re.sub(r"\s+", " ", str(query or "").strip().lower())


def _detect_intent(query: str) -> str:
    q = _normalize(query)

    if any(token in q for token in ("진행률", "로드맵", "남은 작업", "개발 진행", "개발률")):
        return "roadmap"

    price_action = any(
        token in q
        for token in (
            "가격 변경안", "가격 조정안", "권장가 만들어", "가격 제안",
            "판매가 변경", "가격 올려", "가격 내려", "가격 수정안",
        )
    )
    if price_action:
        return "price_proposal"

    if any(token in q for token in ("역마진", "적자 상품", "마이너스 마진", "손해 상품")):
        return "negative_margin"

    if (
        "마진" in q
        and any(token in q for token in ("미달", "낮", "위험", "부족", "목표"))
    ):
        return "below_target_margin"

    if any(token in q for token in ("품절", "저재고", "재고 위험", "재고 미확인", "재고 문제")):
        return "inventory_risk"

    if any(token in q for token in ("순이익", "실손익", "실제 이익", "정산", "손익")):
        return "profit"

    if any(token in q for token in ("실패 작업", "오류 작업", "failed job", "실패 task", "실패 태스크")):
        return "failed_jobs"

    if any(token in q for token in ("승인 대기", "승인할", "approval")):
        return "pending_approvals"

    if any(token in q for token in ("outbox", "dead letter", "재시도 command", "전송 실패")):
        return "outbox_attention"

    if any(token in q for token in ("전체 현황", "운영 현황", "상태 알려", "문제 있어", "이상 있어")):
        return "overview"

    return "overview"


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
) -> dict[str, Any]:
    """Answer one grounded operations question or create safe action proposals."""
    ensure_os_schema()
    tid = int(tenant_id)
    text = str(query or "").strip()
    if not text:
        raise ValueError("질문을 입력해주세요.")

    intent = _detect_intent(text)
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
                f"총비용 {int(m['total_cost_krw']):,}원, "
                f"순이익 {int(m['net_profit_krw']):,}원, "
                f"마진율 {float(m['margin_rate']) * 100:.1f}%입니다."
            ),
            "rows": board["items"][:row_limit],
            "proposals": [],
            "requires_approval": False,
            "grounded_on": ["os_settlement_lines", "os_sales_order_items", "os_sales_orders"],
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
