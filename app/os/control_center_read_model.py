"""Automation, integration and AI operations read models for Commerce OS v4."""
from __future__ import annotations

import json
from typing import Any

from app.config import get_settings
from app.db import get_db
from app.integrations.marketplaces import list_marketplace_adapters
from app.os.automation_engine import list_ai_action_proposals, list_automation_rules, list_automation_runs
from app.os.commerce_automation_models import OSSchedulerRule
from app.os.connections import get_connections
from app.os.live_ops_read_model import inventory_board, pricing_board, settlement_board
from app.os.models import OSApprovalRequest, OSBackgroundTask, OSSupplier
from app.os.saas_models import OSMarketplaceAccount, OSOutboxEvent, OSSupplierAccount
from app.os.schema import ensure_os_schema
from app.platforms.smartstore import commerce_secret_valid


def _loads(value: str, default: Any) -> Any:
    try:
        parsed = json.loads(value or "")
        return parsed if parsed is not None else default
    except Exception:
        return default


def automation_board(tenant_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    rules = list_automation_rules(tid)
    proposals = list_ai_action_proposals(tid, limit=100)
    runs = list_automation_runs(tid, limit=100)
    with get_db() as db:
        schedulers = db.query(OSSchedulerRule).order_by(OSSchedulerRule.task_type.asc()).all()
        pending_approvals = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == tid,
            OSApprovalRequest.status == "pending",
        ).count()
    return {
        "metrics": {
            "workflow_rules": len(rules),
            "enabled_rules": sum(1 for row in rules if row["enabled"]),
            "scheduler_rules": len(schedulers),
            "enabled_schedulers": sum(1 for row in schedulers if row.enabled),
            "action_proposals": len(proposals),
            "pending_approvals": int(pending_approvals),
            "workflow_runs": len(runs),
            "failed_runs": sum(1 for row in runs if row["status"] == "failed"),
            "partial_runs": sum(1 for row in runs if row["status"] == "partial"),
        },
        "rules": rules,
        "schedulers": [{
            "id": int(row.id),
            "task_type": row.task_type,
            "enabled": bool(row.enabled),
            "interval_minutes": int(row.interval_minutes or 0),
            "queue_name": row.queue_name,
            "payload": _loads(row.payload_json, {}),
            "description": row.description,
            "last_enqueued_at": row.last_enqueued_at,
            "scope": "legacy_global",
        } for row in schedulers],
        "proposals": proposals,
        "runs": runs,
    }


def integration_board(tenant_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    s = get_settings()
    marketplace_configured = {
        "coupang": bool(s.coupang_access_key and s.coupang_secret_key and s.coupang_vendor_id),
        "smartstore": bool(s.naver_client_id and commerce_secret_valid(s.naver_client_secret)),
    }
    supplier_integrations = {row["code"]: row for row in get_connections() if row["kind"] == "공급처"}
    supplier_configured = {code: row["configured"] for code, row in supplier_integrations.items()}

    with get_db() as db:
        market_accounts = db.query(OSMarketplaceAccount).filter(
            OSMarketplaceAccount.tenant_id == tid
        ).order_by(OSMarketplaceAccount.platform, OSMarketplaceAccount.account_key).all()
        supplier_accounts = (
            db.query(OSSupplierAccount, OSSupplier)
            .join(OSSupplier, OSSupplier.id == OSSupplierAccount.supplier_id)
            .filter(OSSupplierAccount.tenant_id == tid)
            .order_by(OSSupplier.code, OSSupplierAccount.account_key)
            .all()
        )
        suppliers = db.query(OSSupplier).order_by(OSSupplier.code).all()

    marketplace_rows: list[dict[str, Any]] = []
    seen_marketplaces: set[str] = set()
    for row in market_accounts:
        platform = str(row.platform or "").lower()
        seen_marketplaces.add(platform)
        marketplace_rows.append({
            "id": int(row.id),
            "platform": platform,
            "account_key": row.account_key,
            "display_name": row.display_name,
            "status": row.status,
            "configured": bool(marketplace_configured.get(platform, False)),
            "credentials_ref": row.credentials_ref,
            "capabilities": _loads(row.capabilities_json, []),
            "last_checked_at": row.last_checked_at,
            "source": "account",
        })
    for platform in list_marketplace_adapters():
        if platform in seen_marketplaces:
            continue
        marketplace_rows.append({
            "id": None,
            "platform": platform,
            "account_key": "default",
            "display_name": platform,
            "status": "configured" if marketplace_configured.get(platform) else "not_configured",
            "configured": bool(marketplace_configured.get(platform)),
            "credentials_ref": f"env:{platform}",
            "capabilities": ["products", "orders", "price", "stock", "tracking"],
            "last_checked_at": None,
            "source": "runtime",
        })

    account_by_supplier = {(supplier.code, account.account_key): (account, supplier) for account, supplier in supplier_accounts}
    supplier_rows: list[dict[str, Any]] = []
    for supplier in suppliers:
        code = str(supplier.code or "").lower()
        matches = [pair for (scode, _), pair in account_by_supplier.items() if scode == code]
        if matches:
            for account, supplier_row in matches:
                supplier_rows.append({
                    "id": int(account.id),
                    "supplier_id": int(supplier_row.id),
                    "code": code,
                    "name": supplier_row.name,
                    "account_key": account.account_key,
                    "status": account.status,
                    "configured": bool(supplier_configured.get(code, True)),
                    "connection_status": supplier_row.connection_status,
                    "capabilities": list(dict.fromkeys([
                        *_loads(account.capabilities_json, _loads(supplier_row.capabilities_json, [])),
                        *supplier_integrations.get(code, {}).get("capabilities", []),
                    ])),
                    "last_checked_at": account.last_checked_at or supplier_row.last_checked_at,
                    "source": "account",
                })
        else:
            supplier_rows.append({
                "id": None,
                "supplier_id": int(supplier.id),
                "code": code,
                "name": supplier.name,
                "account_key": "default",
                "status": "configured" if supplier_configured.get(code, False) else "not_configured",
                "configured": bool(supplier_configured.get(code, False)),
                "connection_status": supplier.connection_status,
                "capabilities": list(dict.fromkeys([
                    *_loads(supplier.capabilities_json, []),
                    *supplier_integrations.get(code, {}).get("capabilities", []),
                ])),
                "last_checked_at": supplier.last_checked_at,
                "source": "runtime",
            })

    seen_suppliers = {row["code"] for row in supplier_rows}
    for code, connection in supplier_integrations.items():
        if code in seen_suppliers:
            continue
        supplier_rows.append({
            "id": None,
            "supplier_id": None,
            "code": code,
            "name": connection["name"],
            "account_key": "default",
            "status": "configured" if connection["configured"] else "not_configured",
            "configured": connection["configured"],
            "connection_status": "",
            "capabilities": connection["capabilities"],
            "last_checked_at": None,
            "source": "runtime",
        })

    return {
        "metrics": {
            "marketplaces": len(marketplace_rows),
            "marketplaces_configured": sum(1 for x in marketplace_rows if x["configured"]),
            "suppliers": len(supplier_rows),
            "suppliers_configured": sum(1 for x in supplier_rows if x["configured"]),
        },
        "marketplaces": marketplace_rows,
        "suppliers": supplier_rows,
    }


def ai_operations_board(tenant_id: int) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    inventory = inventory_board(tid, limit=500)
    pricing = pricing_board(tid, limit=500)
    settlement = settlement_board(tid, limit=500)
    proposals = list_ai_action_proposals(tid, limit=100)
    settings = get_settings()

    with get_db() as db:
        failed_tasks = db.query(OSBackgroundTask).filter(
            OSBackgroundTask.tenant_id == tid,
            OSBackgroundTask.status.in_(["failed", "orphaned"]),
        ).count()
        outbox_attention = db.query(OSOutboxEvent).filter(
            OSOutboxEvent.tenant_id == tid,
            OSOutboxEvent.status.in_(["retry", "dead"]),
        ).count()
        pending_approvals = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.tenant_id == tid,
            OSApprovalRequest.status == "pending",
        ).count()

    insights: list[dict[str, Any]] = []
    def add(severity: str, code: str, title: str, detail: str, count: int = 0) -> None:
        insights.append({
            "severity": severity, "code": code, "title": title, "detail": detail, "count": int(count)
        })

    if pricing["metrics"]["negative_margin"]:
        add("critical", "NEGATIVE_MARGIN", "역마진 Listing 감지", "판매가가 추정 원가/수수료보다 낮은 Listing을 우선 검토하세요.", pricing["metrics"]["negative_margin"])
    if pricing["metrics"]["below_target"]:
        add("warning", "BELOW_TARGET_MARGIN", "목표마진 미달", "목표 마진보다 낮은 Listing의 가격 제안과 공급가를 검토하세요.", pricing["metrics"]["below_target"])
    if inventory["metrics"]["sold_out"]:
        add("critical", "SUPPLIER_SOLD_OUT", "공급처 품절", "공급처 관측재고가 0인 상품이 있습니다.", inventory["metrics"]["sold_out"])
    if inventory["metrics"]["unknown_stock"]:
        add("warning", "UNKNOWN_STOCK", "재고 미확인", "재고가 확인되지 않은 상품은 자동 품절 판단에서 제외됩니다.", inventory["metrics"]["unknown_stock"])
    if inventory["metrics"]["stale"]:
        add("warning", "STALE_STOCK", "공급처 재고 정보 지연", f"{inventory['freshness_hours']}시간 이상 갱신되지 않은 Offer가 있습니다.", inventory["metrics"]["stale"])
    if settlement["metrics"]["cost_incomplete_lines"]:
        add(
            "warning",
            "SETTLEMENT_COST_GAPS",
            "정산 핵심비용 근거 누락",
            "공급가·배송비·플랫폼 수수료 중 근거가 부족한 P&L 원장을 먼저 보완하세요.",
            settlement["metrics"]["cost_incomplete_lines"],
        )
    if settlement["metrics"]["missing_settlement_items"]:
        add(
            "warning",
            "SETTLEMENT_LEDGER_MISSING",
            "정산 원장 미생성 주문품목",
            "취소되지 않은 주문품목 중 아직 P&L 원장이 없는 항목이 있습니다.",
            settlement["metrics"]["missing_settlement_items"],
        )
    if settlement["metrics"]["net_profit_krw"] < 0:
        add(
            "critical",
            "NEGATIVE_RECORDED_PROFIT",
            "기록 손익 적자",
            "현재 원장에 기록된 비용 기준 누적 순이익이 음수입니다. 비용 완전성을 함께 확인하세요.",
        )
    if failed_tasks:
        add("warning", "FAILED_JOBS", "실패 작업 존재", "실패 또는 orphaned background task를 운영 화면에서 확인하세요.", failed_tasks)
    if outbox_attention:
        add("critical", "OUTBOX_ATTENTION", "Command 재시도/Dead Letter", "외부 변경 Command 전달에 운영자 확인이 필요합니다.", outbox_attention)
    if pending_approvals:
        add("info", "PENDING_APPROVALS", "승인 대기", "외부 변경 전에 확인해야 할 승인 요청이 있습니다.", pending_approvals)
    if not insights:
        add("ok", "NO_CRITICAL_FINDINGS", "즉시 조치할 핵심 이상 없음", "현재 v4 운영지표에서 우선순위 높은 이상을 찾지 못했습니다.")

    severity_rank = {"critical": 0, "warning": 1, "info": 2, "ok": 3}
    insights.sort(key=lambda x: (severity_rank.get(x["severity"], 9), -int(x["count"])))
    return {
        "providers": {
            "claude_configured": bool(settings.claude_api_key),
            "openai_configured": bool(settings.openai_api_key),
            "image_ai_enabled": bool(settings.image_ai_enabled),
        },
        "metrics": {
            "insights": len(insights),
            "critical": sum(1 for x in insights if x["severity"] == "critical"),
            "warnings": sum(1 for x in insights if x["severity"] == "warning"),
            "proposals": len(proposals),
            "pending_approvals": int(pending_approvals),
            "failed_tasks": int(failed_tasks),
        },
        "insights": insights,
        "proposals": proposals,
        "snapshot": {
            "inventory": inventory["metrics"],
            "pricing": pricing["metrics"],
            "settlement": settlement["metrics"],
        },
    }
