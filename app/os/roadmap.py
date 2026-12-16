"""Engineering roadmap exposed by Commerce OS for project monitoring.

Percentages are weighted engineering completion estimates, not business KPIs.
Update this file whenever a milestone materially changes.
"""
from __future__ import annotations

from typing import Any


ROADMAP_UPDATED_AT = "2026-12-16"

_PHASES: tuple[dict[str, Any], ...] = (
    {
        "key": "architecture",
        "name": "Commerce OS 아키텍처 기반",
        "weight": 12,
        "completion": 100,
        "status": "complete",
        "done": ["PostgreSQL source of truth", "Modular Monolith", "tenant foundation"],
        "remaining": [],
    },
    {
        "key": "migration_runtime",
        "name": "실데이터 마이그레이션·Runtime",
        "weight": 10,
        "completion": 100,
        "status": "complete",
        "done": ["SQLite→PostgreSQL", "Alembic", "runtime health ready", "Docker CI"],
        "remaining": [],
    },
    {
        "key": "integration_fabric",
        "name": "Adapter·Outbox·Queue 실행망",
        "weight": 10,
        "completion": 100,
        "status": "complete",
        "done": ["Marketplace Adapter", "Transactional Outbox", "domain queues", "dangerous isolation"],
        "remaining": [],
    },
    {
        "key": "commerce_domains",
        "name": "상품·주문·발주·배송·가격·재고·정산",
        "weight": 14,
        "completion": 100,
        "status": "complete",
        "done": ["canonical product/order", "fulfillment", "inventory", "pricing", "P&L ledger", "profit completeness evidence boundary", "order state reconciliation", "tenant-scoped claim lifecycle state machine", "claim hold/release and cancellation reconciliation", "tracking Approval/Outbox/Adapter command pipeline"],
        "remaining": [],
    },
    {
        "key": "web_console",
        "name": "Next.js 운영 콘솔 전환",
        "weight": 10,
        "completion": 100,
        "status": "complete",
        "done": ["overview", "products", "orders", "fulfillment", "inventory", "pricing", "settlement", "operations", "approval execution UX", "workflow run history", "runtime recovery controls", "Dead Letter retry UX", "product/order detail drawers", "tenant-safe bulk shipment hold/release", "supplier mapping and verification workspace", "verified-cost pricing workspace with Preview→Approval", "verified-stock inventory workspace with bulk policy and Preview→Approval", "settlement profit workspace with cost completeness and risk filters", "visual WHEN→IF→THEN workflow builder", "Streamlit retirement and rollback plan"],
        "remaining": [],
    },
    {
        "key": "automation",
        "name": "Workflow·도메인 이벤트 자동화",
        "weight": 10,
        "completion": 100,
        "status": "complete",
        "done": ["WHEN/IF/THEN rules", "safe task boundary", "state events", "inventory/settlement/pricing events", "order/claim event coverage", "workflow run journal and UI", "visual capability catalog and rule validation", "$fact dynamic event-to-action bindings", "inventory automation converted from direct mutation to Proposal→Approval→Outbox→Worker", "verified fresh supplier stock gate for inventory automation"],
        "remaining": [],
    },
    {
        "key": "ai_operations",
        "name": "AI Operations Agent",
        "weight": 10,
        "completion": 100,
        "status": "complete",
        "done": ["operational insights", "action proposals", "grounded natural-language query", "proposal→approval conversion", "validated LLM planner abstraction", "deterministic privacy-first fallback", "tenant/user-scoped multi-turn context", "planner diagnostics and conversation UI"],
        "remaining": [],
    },
    {
        "key": "security_saas",
        "name": "개인 전용 보안·인증·권한",
        "weight": 8,
        "completion": 100,
        "status": "complete",
        "done": ["tenant/account schema", "credential references", "control token", "tenant-scoped approval/operation gate", "bcrypt user authentication", "revocable user sessions", "RBAC API gates", "browser login/session UX", "account visibility", "tenant-scoped product/listing/order identities", "owner user management UX", "last-owner protection", "session revoke on disable", "secret file indirection", "AES-GCM order PII encryption", "plaintext migration and readiness gate"],
        "remaining": [],
    },
    {
        "key": "resilience",
        "name": "관측성·백업·복구·장애대응",
        "weight": 8,
        "completion": 100,
        "status": "complete",
        "done": ["health checks", "audit/state history", "retry/dead outbox", "CI runtime smoke", "workflow execution journal", "safe task auto/manual recovery", "container healthcheck isolation", "DLQ operator recovery UX", "PostgreSQL backup/restore drill", "backup SHA-256 and row-count verification", "Sentry error capture", "OpenTelemetry OTLP traces", "request-id correlation", "PII-safe telemetry scrubber"],
        "remaining": [],
    },
    {
        "key": "release",
        "name": "성능·QA·상용 출시",
        "weight": 8,
        "completion": 95,
        "status": "in_progress",
        "done": ["automated pytest/CI baseline", "production readiness gate", "release readiness console", "deployment blocker report", "live read-only E2E smoke", "concurrent API load smoke", "stateful marketplace sandbox lifecycle contracts", "single-owner unlimited mode", "credentialed live read-only marketplace verifier", "PII-safe credential validation guardrails", "tenant onboarding console", "getting-started operations guide", "loopback-only personal production profile", "safe secret/bootstrap automation", "verified-backup-first deployment workflow", "PostgreSQL password rotation helper", "credentialed live read-only validation run", "personal production deployment run"],
        "remaining": ["live order_sync task lifecycle validation", "steady-state degraded runtime cleanup"],
    },
)


def get_roadmap() -> dict[str, Any]:
    weighted = sum(float(row["weight"]) * float(row["completion"]) / 100.0 for row in _PHASES)
    total_weight = sum(float(row["weight"]) for row in _PHASES) or 100.0
    overall = round(weighted / total_weight * 100.0, 1)
    phases = [dict(row) for row in _PHASES]
    remaining = [
        {"phase": row["name"], "task": task}
        for row in phases
        for task in row["remaining"]
    ]
    next_tasks = remaining[:8]
    return {
        "overall_percent": overall,
        "updated_at": ROADMAP_UPDATED_AT,
        "completed_phases": sum(1 for row in phases if row["completion"] >= 100),
        "phase_count": len(phases),
        "phases": phases,
        "next_tasks": next_tasks,
        "note": "가중 엔지니어링 완성도 추정치이며 매출/사업 성과 지표가 아닙니다.",
    }
