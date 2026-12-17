"""Read-only operations briefing for a single-owner commerce control plane."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.dangerous_guardrails import guardrail_status
from app.os.models import (
    OSApprovalRequest,
    OSFulfillment,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
)
from app.os.saas_models import OSOutboxEvent
from app.os.schema import ensure_os_schema


def operations_briefing(*, tenant_id: int = 1, now: datetime | None = None) -> dict[str, Any]:
    ensure_os_schema()
    now = now or datetime.utcnow()
    outbox_cutoff = now - timedelta(minutes=10)
    approval_cutoff = now - timedelta(hours=6)
    approved_cutoff = now - timedelta(minutes=30)
    tracking_cutoff = now - timedelta(hours=24)

    with get_db() as db:
        dead_outbox = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == int(tenant_id),
            OSOutboxEvent.status == "dead",
        ).count()
        delayed_outbox = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == int(tenant_id),
            OSOutboxEvent.status.in_(["pending", "retry", "processing"]),
            OSOutboxEvent.created_at < outbox_cutoff,
        ).count()

        stale_pending_approvals = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == int(tenant_id),
            OSApprovalRequest.status == "pending",
            OSApprovalRequest.requested_at < approval_cutoff,
        ).count()
        stale_approved = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == int(tenant_id),
            OSApprovalRequest.status == "approved",
            OSApprovalRequest.decided_at.isnot(None),
            OSApprovalRequest.decided_at < approved_cutoff,
        ).count()

        tracking_delay = (
            db.query(OSFulfillment)
            .join(OSSalesOrderItem, OSSalesOrderItem.id == OSFulfillment.order_item_id)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSalesOrder.tenant_id == int(tenant_id),
                OSFulfillment.status.in_(["ordered", "shipping"]),
                OSFulfillment.tracking_number == "",
                OSFulfillment.ordered_at.isnot(None),
                OSFulfillment.ordered_at < tracking_cutoff,
            )
            .count()
        )

        unattributed_ad = db.query(OSSettlementLine).filter(
            OSSettlementLine.tenant_id == int(tenant_id),
            OSSettlementLine.ad_cost_attribution_status == "unattributed",
            OSSettlementLine.gross_revenue_krw > 0,
        ).count()

        mapping_exceptions = (
            db.query(OSSalesOrderItem)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSalesOrder.tenant_id == int(tenant_id),
                OSSalesOrderItem.exception_code != "",
            )
            .count()
        )

    guardrails = guardrail_status(tenant_id=int(tenant_id))
    blocked_actions = [
        {
            "action_type": row.get("action_type"),
            "reasons": row.get("reasons") or [],
            "evidence": row.get("evidence") or {},
        }
        for row in guardrails.get("actions", [])
        if not row.get("allowed", True)
    ]
    circuit_open = sum(
        1
        for row in blocked_actions
        if "failure_circuit_open" in (row.get("reasons") or [])
    )

    cards = [
        {
            "code": "OUTBOX_DEAD",
            "severity": "critical" if dead_outbox else "ok",
            "count": int(dead_outbox),
            "title": "데드 아웃박스",
            "message": "외부 명령 재처리 또는 원인 확인이 필요합니다.",
            "href": "/operations",
        },
        {
            "code": "OUTBOX_DELAYED",
            "severity": "warning" if delayed_outbox else "ok",
            "count": int(delayed_outbox),
            "title": "지연 아웃박스",
            "message": "10분 이상 처리되지 않은 명령입니다.",
            "href": "/operations",
        },
        {
            "code": "APPROVAL_STALE",
            "severity": "warning" if stale_pending_approvals else "ok",
            "count": int(stale_pending_approvals),
            "title": "장기 승인 대기",
            "message": "6시간 이상 검토되지 않은 Approval입니다.",
            "href": "/approvals",
        },
        {
            "code": "APPROVED_NOT_EXECUTED",
            "severity": "critical" if stale_approved else "ok",
            "count": int(stale_approved),
            "title": "승인 후 미실행",
            "message": "승인 후 30분 이상 consumed 되지 않은 위험 작업입니다.",
            "href": "/approvals?status=approved",
        },
        {
            "code": "TRACKING_DELAY",
            "severity": "warning" if tracking_delay else "ok",
            "count": int(tracking_delay),
            "title": "송장 등록 지연",
            "message": "발주 후 24시간 이상 송장이 확인되지 않은 품목입니다.",
            "href": "/fulfillment",
        },
        {
            "code": "AD_UNATTRIBUTED",
            "severity": "warning" if unattributed_ad else "ok",
            "count": int(unattributed_ad),
            "title": "광고비 미귀속",
            "message": "매출은 있으나 광고비 귀속 상태가 확정되지 않은 정산입니다.",
            "href": "/settlement",
        },
        {
            "code": "ORDER_MAPPING",
            "severity": "warning" if mapping_exceptions else "ok",
            "count": int(mapping_exceptions),
            "title": "주문 매핑 예외",
            "message": "상품·옵션·공급처 연결을 확정하지 못한 주문 품목입니다.",
            "href": "/orders",
        },
        {
            "code": "DANGEROUS_CIRCUIT",
            "severity": "critical" if circuit_open else ("warning" if blocked_actions else "ok"),
            "count": len(blocked_actions),
            "title": "위험 작업 Guardrail",
            "message": "Circuit 또는 변경 상한으로 현재 차단된 위험 작업 종류입니다.",
            "href": "/operations",
        },
    ]

    critical = sum(int(row["count"]) for row in cards if row["severity"] == "critical")
    warnings = sum(int(row["count"]) for row in cards if row["severity"] == "warning")
    attention = [row for row in cards if row["severity"] != "ok"]
    status = "critical" if critical else ("attention" if warnings else "healthy")

    return {
        "ok": True,
        "tenant_id": int(tenant_id),
        "generated_at": now,
        "status": status,
        "critical_count": critical,
        "warning_count": warnings,
        "attention_category_count": len(attention),
        "cards": cards,
        "attention": attention,
        "blocked_actions": blocked_actions,
        "guardrail_policy": guardrails.get("policy") or {},
    }
