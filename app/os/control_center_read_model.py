"""Automation, integration and AI operations read models for Commerce OS v4."""
from __future__ import annotations

import json
from typing import Any

from app.config import get_settings
from app.db import get_db
from app.integrations.marketplaces import list_marketplace_adapters
from app.os.automation_engine import list_ai_action_proposals, list_automation_rules, list_automation_runs
from app.os.commerce_automation_models import OSSchedulerRule
from app.os.live_ops_read_model import inventory_board, pricing_board, settlement_board
from app.os.models import OSApprovalRequest, OSBackgroundTask, OSSupplier
from app.os.saas_models import OSMarketplaceAccount, OSOutboxEvent, OSSupplierAccount
from app.os.schema import ensure_os_schema
from app.platforms.smartstore import commerce_secret_valid
from app.suppliers.registry import list_registered as list_supplier_adapters
from app.os.supplier_connections import validation_snapshot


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
    """Return truthful integration state.

    Credentials configured != API verified. Marketplace-import bridge suppliers are
    deliberately excluded from wholesale supplier counts.
    """
    ensure_os_schema()
    tid = int(tenant_id)
    s = get_settings()
    marketplace_configured = {
        "coupang": bool(s.coupang_access_key and s.coupang_secret_key and s.coupang_vendor_id),
        "smartstore": bool(s.naver_client_id and commerce_secret_valid(s.naver_client_secret)),
    }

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
        db_suppliers = db.query(OSSupplier).order_by(OSSupplier.code).all()

    marketplace_rows: list[dict[str, Any]] = []
    market_by_platform = {str(row.platform or "").lower(): row for row in market_accounts}
    for platform in list_marketplace_adapters():
        account = market_by_platform.get(platform)
        live = validation_snapshot("marketplace", platform)
        configured = bool(marketplace_configured.get(platform))
        marketplace_rows.append({
            "id": int(account.id) if account else None,
            "platform": platform,
            "account_key": str(account.account_key or "default") if account else "default",
            "display_name": str(account.display_name or platform) if account else platform,
            "status": (
                "verified" if live and live.get("ok")
                else "verification_failed" if live
                else "configured" if configured
                else "not_configured"
            ),
            "configured": configured,
            "credentials_ref": str(account.credentials_ref or f"env:{platform}") if account else f"env:{platform}",
            "capabilities": (
                _loads(account.capabilities_json, [])
                if account else ["products", "orders", "price", "stock", "tracking"]
            ),
            "last_checked_at": (live or {}).get("checked_at") or (account.last_checked_at if account else None),
            "connection_status": (live or {}).get("status") or "not_checked",
            "connection_detail": (live or {}).get("detail") or "",
            "source": "account" if account else "runtime",
        })

    db_by_code = {str(row.code or "").lower(): row for row in db_suppliers}
    account_by_code: dict[str, list[Any]] = {}
    for account, supplier in supplier_accounts:
        account_by_code.setdefault(str(supplier.code or "").lower(), []).append(account)

    supplier_rows: list[dict[str, Any]] = []
    registered = list_supplier_adapters()
    for meta in registered:
        code = str(meta.get("supplier_id") or "").lower()
        supplier = db_by_code.get(code)
        accounts = account_by_code.get(code) or []
        account = accounts[0] if accounts else None
        configured = bool(meta.get("available"))
        live = validation_snapshot("supplier", code)
        supplier_rows.append({
            "id": int(account.id) if account else None,
            "supplier_id": int(supplier.id) if supplier else None,
            "code": code,
            "name": str(meta.get("display_name") or (supplier.name if supplier else code)),
            "account_key": str(account.account_key or "default") if account else "default",
            "status": (
                "verified" if live and live.get("ok")
                else "verification_failed" if live
                else "configured" if configured
                else "not_configured"
            ),
            "configured": configured,
            "connection_status": (live or {}).get("status") or "not_checked",
            "connection_detail": (live or {}).get("detail") or "",
            "capabilities": list(meta.get("capabilities") or []),
            "integration_mode": str(meta.get("integration_mode") or "adapter"),
            "last_checked_at": (live or {}).get("checked_at") or (
                account.last_checked_at if account else supplier.last_checked_at if supplier else None
            ),
            "source": "runtime-adapter",
        })

    # Legacy marketplace catalog bridges are not wholesale suppliers.
    import_rows: list[dict[str, Any]] = []
    for supplier in db_suppliers:
        code = str(supplier.code or "").lower()
        if not (
            code.endswith("_import")
            or code.startswith("coupang_import")
            or code.startswith("smartstore_import")
            or code.startswith("market_clone_")
        ):
            continue
        import_rows.append({
            "supplier_id": int(supplier.id),
            "code": code,
            "name": supplier.name,
            "purpose": "판매채널 상품 역수집/호환 브리지",
            "connection_status": supplier.connection_status,
            "last_checked_at": supplier.last_checked_at,
        })

    return {
        "metrics": {
            "marketplaces": len(marketplace_rows),
            "marketplaces_configured": sum(1 for row in marketplace_rows if row["configured"]),
            "marketplaces_verified": sum(1 for row in marketplace_rows if row["connection_status"] == "verified"),
            "suppliers": len(supplier_rows),
            "suppliers_configured": sum(1 for row in supplier_rows if row["configured"]),
            "suppliers_verified": sum(1 for row in supplier_rows if row["connection_status"] == "verified"),
            "import_bridges": len(import_rows),
        },
        "marketplaces": marketplace_rows,
        "suppliers": supplier_rows,
        "imports": import_rows,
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
