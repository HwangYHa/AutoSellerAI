"""Stable tenant-aware HTTP contract for AutoSellerAI Commerce OS v4."""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from typing import Any, Generic, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import get_db
from app.integrations.marketplaces import list_marketplace_adapters
from app.observability import observability_status
from app.suppliers.registry import supplier_codes
from app.os.ai_agent import query_operations_conversation
from app.os.ad_attribution import ad_cost_fact_status, ingest_ad_cost_facts, reconcile_ad_cost_facts
from app.os.ai_conversation import conversation_view
from app.os.approval_execution import stage_approved_action
from app.os.approvals import decide_approval
from app.os.auth import (
    AuthActor,
    authenticate,
    bootstrap_owner,
    create_user,
    list_users,
    revoke_session,
    update_user_role,
    update_user_status,
)
from app.os.auth_http import current_actor, require_permission, tenant_id
from app.os.automation_engine import (
    process_automation_event,
    save_automation_rule,
    set_automation_rule_enabled,
    workflow_builder_catalog,
)
from app.os.dangerous_guardrails import guardrail_status
from app.os.fulfillment_automation import register_non_dropship_tracking
from app.os.fulfillment_modes import fulfillment_profile, update_fulfillment_profile
from app.os.learning import learning_profile, refresh_profit_learning_signals
from app.os.profit_simulator import simulate_listing
from app.os.shadow_mode import evaluate_shadow_action
from app.os.supplier_failover import evaluate_supplier_failover
from app.os.control_center_read_model import (
    ai_operations_board,
    automation_board,
    integration_board,
)
from app.os.commands import COMMAND_ROUTES, stage_command
from app.os.commerce_ops import set_shipment_hold
from app.os.models import OSApprovalRequest, OSBackgroundTask, OSSettlementLine, OSAuditEvent
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.operations import request_order_fulfillment
from app.os.inventory_ops_service import create_inventory_stock_proposals, update_inventory_policies
from app.os.product_bulk import create_bulk_price_proposals, create_listing_price_proposals
from app.os.supplier_mapping_read_model import supplier_mapping_board
from app.os.sourcing_intelligence import import_sourcing_item, provider_status, search_sourcing_intelligence
from app.os.seo_console import seo_board
from app.os.growth_console import create_growth_workflow, growth_board, plan_growth_workflow
from app.orchestration.oneclick import get_process_status, get_next_stage, run_safe_oneclick
from app.os.supplier_mapping_service import link_supplier_candidate, search_supplier_candidates
from app.os.supplier_verification_service import supplier_offer_verification_board, update_supplier_offer_verification
from app.os.live_ops_read_model import fulfillment_board, inventory_board, pricing_board, settlement_board
from app.os.settlement_truth import apply_ad_cost_attribution
from app.os.roadmap import get_roadmap
from app.os.release_readiness import get_production_readiness
from app.os.operations_briefing import operations_briefing
from app.os.order_mapping import reconcile_order_item_mappings
from app.os.outbox_recovery import retry_dead_outbox_event
from app.os.runtime_health import get_runtime_health
from app.os.task_recovery import recover_stale_safe_tasks
from app.os.read_model_v4 import (
    approvals,
    jobs,
    order_detail,
    orders,
    outbox_events,
    overview,
    product_detail,
    products,
    transitions,
)
from app.os.tasks import COMMERCE_QUEUE_NAMES, enqueue_task


T = TypeVar("T")

router = APIRouter(prefix="/api/v4", tags=["commerce-os-v4"])


class ApiMeta(BaseModel):
    api_version: str = "v4"
    tenant_id: int
    marketplaces: list[str]
    command_types: list[str]
    queues: list[str]


class CollectionResponse(BaseModel, Generic[T]):
    items: list[T]
    count: int
    limit: int
    offset: int = 0


class ApprovalDecisionRequest(BaseModel):
    approve: bool
    actor: str = "user"


class CommandReceipt(BaseModel):
    ok: bool
    outbox_event_id: int
    event_key: str
    event_type: str
    status: str
    correlation_id: str = ""


class SafeTaskRequest(BaseModel):
    task_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    dedupe_key: str = ""


class OrderSyncRequest(BaseModel):
    hours: int = Field(default=168, ge=1, le=720)


class IntegrationSettingsRequest(BaseModel):
    values: dict[str, str] = Field(default_factory=dict, max_length=30)
    remove: set[str] = Field(default_factory=set, max_length=30)


class OrderMappingReconcileRequest(BaseModel):
    limit: int = Field(default=1000, ge=1, le=5000)


class FulfillmentProfileRequest(BaseModel):
    fulfillment_mode: str = Field(min_length=1, max_length=30)
    variant_id: int | None = Field(default=None, gt=0)
    unit_cost_krw: int | None = Field(default=None, ge=0)
    shipping_cost_krw: int | None = Field(default=None, ge=0)
    stock_qty: int | None = Field(default=None, ge=0)
    unit_cost_known: bool = False
    shipping_cost_known: bool = False
    stock_known: bool = False
    lead_time_days: int = Field(default=0, ge=0, le=3650)


class FulfillmentTrackingRequest(BaseModel):
    delivery_company: str = Field(min_length=1, max_length=80)
    tracking_number: str = Field(min_length=1, max_length=140)


class SettlementAdAttributionRequest(BaseModel):
    status: str
    ad_cost_krw: int = Field(default=0, ge=0)
    source_ref: str = Field(min_length=1, max_length=240)


class AdCostFactInput(BaseModel):
    fact_key: str = Field(default="", max_length=200)
    platform: str = Field(min_length=1, max_length=40)
    source_type: str = Field(default="report", min_length=1, max_length=60)
    source_ref: str = Field(min_length=1, max_length=240)
    external_order_id: str = Field(default="", max_length=220)
    external_item_id: str = Field(default="", max_length=220)
    external_product_id: str = Field(default="", max_length=220)
    attribution_status: str = Field(default="unattributed", max_length=20)
    ad_cost_krw: int = Field(default=0, ge=0)
    observed_at: datetime | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class AdCostFactBatchRequest(BaseModel):
    facts: list[AdCostFactInput] = Field(min_length=1, max_length=2000)
    reconcile: bool = True


class ProfitSimulationRequest(BaseModel):
    listing_id: int = Field(gt=0)
    sale_price_krw: int | None = Field(default=None, ge=0)
    target_margin_bps: int = Field(default=3000, ge=0, le=9000)
    return_rate_bps: int = Field(default=0, ge=0, le=10000)
    return_cost_per_return_krw: int = Field(default=0, ge=0)
    ad_cost_krw: int = Field(default=0, ge=0)


class ShadowActionRequest(BaseModel):
    action_type: str = Field(min_length=1, max_length=120)
    payload: dict[str, Any] = Field(default_factory=dict)


class SupplierFailoverRequest(BaseModel):
    listing_variant_id: int | None = Field(default=None, gt=0)
    create_proposals: bool = True
    limit: int = Field(default=200, ge=1, le=1000)


class SupplierSyncRequest(BaseModel):
    supplier_codes: list[str] = Field(default_factory=lambda: list(supplier_codes()))
    limit: int = Field(default=100, ge=1, le=500)
    create_failover_proposals: bool = True


class WorkflowRuleRequest(BaseModel):
    name: str
    trigger_type: str
    conditions: list[dict[str, Any]] = Field(default_factory=list)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    description: str = ""
    risk_mode: str = "approval"
    enabled: bool = True
    priority: int = 100


class WorkflowEnabledRequest(BaseModel):
    enabled: bool


class WorkflowEventRequest(BaseModel):
    event_type: str
    facts: dict[str, Any] = Field(default_factory=dict)


class AIAgentQueryRequest(BaseModel):
    query: str
    limit: int = Field(default=20, ge=1, le=50)
    conversation_id: str = Field(default="", max_length=64)


class OutboxRetryRequest(BaseModel):
    actor: str = "user"
    extra_attempts: int = Field(default=3, ge=1, le=10)


class AuthBootstrapRequest(BaseModel):
    tenant_id: int = 1
    email: str
    password: str
    display_name: str = ""


class AuthLoginRequest(BaseModel):
    tenant_slug: str = "default"
    email: str
    password: str


class UserCreateRequest(BaseModel):
    email: str
    password: str
    display_name: str = ""
    role: str = "viewer"


class UserRoleRequest(BaseModel):
    role: str


class UserStatusRequest(BaseModel):
    status: str


class BulkShipmentHoldRequest(BaseModel):
    order_item_ids: list[int] = Field(min_length=1, max_length=500)
    hold: bool
    reason: str = Field(default="", max_length=500)


class BulkProductPriceProposalRequest(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=200)


class BulkListingPriceProposalRequest(BaseModel):
    listing_ids: list[int] = Field(min_length=1, max_length=200)


class BulkInventoryPolicyRequest(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=200)
    safety_stock: int | None = Field(default=None, ge=0)
    reserved_qty: int | None = Field(default=None, ge=0)
    auto_soldout: bool | None = None
    sellable: bool | None = None
    note: str | None = Field(default=None, max_length=500)


class BulkInventoryStockProposalRequest(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=200)


class SupplierAutoMatchRequest(BaseModel):
    limit: int = Field(default=10, ge=1, le=25)
    start_after: int | None = Field(default=None, ge=0)
    supplier_codes: list[str] = Field(default_factory=lambda: list(supplier_codes()))
    candidates_per_supplier: int = Field(default=5, ge=1, le=10)
    dry_run: bool = True


class SupplierAutomationSettingsRequest(BaseModel):
    auto_match_enabled: bool = False
    auto_match_interval_minutes: int = Field(default=180, ge=30, le=1440)
    supplier_refresh_enabled: bool = False
    supplier_refresh_interval_minutes: int = Field(default=360, ge=30, le=1440)


class SupplierLinkRequest(BaseModel):
    supplier_code: str = Field(min_length=1, max_length=40)
    supplier_product_id: str = Field(min_length=1, max_length=220)


class SourcingSearchRequest(BaseModel):
    keyword: str = Field(min_length=1, max_length=120)
    suppliers: list[str] = Field(default_factory=list)
    min_price: int = Field(default=3000, ge=0, le=100000000)
    moq: int = Field(default=1, ge=1, le=10000)
    limit_per_supplier: int = Field(default=20, ge=1, le=50)
    trend_days: int = Field(default=365, ge=30, le=1825)


class SourcingImportRequest(BaseModel):
    source: str = Field(min_length=1, max_length=40)
    source_id: str = Field(min_length=1, max_length=220)
    sell_price: float = Field(gt=0)
    ai_enhance: bool = True


class SeoAuditRequest(BaseModel):
    product_ids: list[int] = Field(default_factory=list, max_length=50)
    platforms: list[str] = Field(default_factory=lambda: ["coupang", "smartstore"])
    deep: bool = True


class SeoCatalogSyncRequest(BaseModel):
    platforms: list[str] = Field(default_factory=lambda: ["coupang", "smartstore"])


class SafeOneclickRequest(BaseModel):
    sync_marketplaces: bool = True
    refresh_images: bool = True


class GrowthWorkflowRequest(BaseModel):
    os_product_id: int = Field(gt=0)
    target_platform: str = Field(default="smartstore", max_length=30)
    destination_url: str = Field(default="", max_length=2000)
    cta_keyword: str = Field(default="", max_length=100)
    threads_angle: str = Field(default="problem_solution", max_length=60)
    threads_tone: str = Field(default="zalpa", max_length=60)


class GrowthPlanRequest(BaseModel):
    force: bool = False


class SupplierOfferVerificationRequest(BaseModel):
    supply_price_krw: int | None = Field(default=None, ge=0)
    shipping_fee_krw: int | None = Field(default=None, ge=0)
    stock_qty: int | None = Field(default=None, ge=0)
    moq: int | None = Field(default=None, ge=1)
    price_known: bool = False
    shipping_fee_known: bool = False
    stock_known: bool = False
    moq_known: bool = False
    variant_identity_verified: bool = False
    online_sale_allowed: bool = False
    authenticity_evidence_available: bool = False
    verification_source: str = Field(default="operator:manual", max_length=80)
    note: str = Field(default="", max_length=4000)


def _require_tenant_approval(approval_id: int, tid: int) -> OSApprovalRequest:
    with get_db() as db:
        row = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.id == int(approval_id),
            OSApprovalRequest.tenant_id == int(tid),
        ).first()
        if row is None:
            raise HTTPException(status_code=404, detail="승인 요청을 찾을 수 없습니다.")
        db.expunge(row)
        return row


@router.post("/auth/bootstrap-owner")
def auth_bootstrap_owner(body: AuthBootstrapRequest) -> dict[str, Any]:
    try:
        return bootstrap_owner(
            tenant_id=int(body.tenant_id),
            email=body.email,
            password=body.password,
            display_name=body.display_name,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/auth/login")
def auth_login(body: AuthLoginRequest) -> dict[str, Any]:
    try:
        return authenticate(
            tenant_slug=body.tenant_slug,
            email=body.email,
            password=body.password,
        )
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@router.get("/auth/me")
def auth_me(actor: AuthActor = Depends(current_actor)) -> dict[str, Any]:
    return {
        "tenant_id": actor.tenant_id,
        "user_id": actor.user_id,
        "email": actor.email,
        "display_name": actor.display_name,
        "role": actor.role,
        "local_fallback": actor.local_fallback,
    }


@router.post("/auth/logout")
def auth_logout(
    x_autoseller_session: str | None = Header(default=None, alias="X-AutoSeller-Session"),
    actor: AuthActor = Depends(current_actor),
) -> dict[str, Any]:
    if actor.local_fallback:
        return {"ok": True, "revoked": False, "local_fallback": True}
    return {"ok": True, "revoked": revoke_session(str(x_autoseller_session or ""))}


@router.get("/users")
def get_users(
    actor: AuthActor = Depends(require_permission("users.manage")),
) -> dict[str, Any]:
    rows = list_users(actor.tenant_id)
    return {"items": rows, "count": len(rows)}


@router.post("/users")
def post_user(
    body: UserCreateRequest,
    actor: AuthActor = Depends(require_permission("users.manage")),
) -> dict[str, Any]:
    try:
        return create_user(
            tenant_id=actor.tenant_id,
            email=body.email,
            password=body.password,
            display_name=body.display_name,
            role=body.role,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/users/{user_id}/role")
def post_user_role(
    user_id: int,
    body: UserRoleRequest,
    actor: AuthActor = Depends(require_permission("users.manage")),
) -> dict[str, Any]:
    try:
        return update_user_role(
            tenant_id=actor.tenant_id,
            user_id=user_id,
            role=body.role,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/users/{user_id}/status")
def post_user_status(
    user_id: int,
    body: UserStatusRequest,
    actor: AuthActor = Depends(require_permission("users.manage")),
) -> dict[str, Any]:
    try:
        return update_user_status(
            tenant_id=actor.tenant_id,
            user_id=user_id,
            status=body.status,
            actor_user_id=actor.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc



@router.get("/meta", response_model=ApiMeta)
def meta(tid: int = Depends(tenant_id)) -> ApiMeta:
    return ApiMeta(
        tenant_id=tid,
        marketplaces=list_marketplace_adapters(),
        command_types=sorted(COMMAND_ROUTES),
        queues=sorted(set(COMMERCE_QUEUE_NAMES)),
    )


@router.get("/overview")
def get_overview(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    return overview(tid)


@router.get("/roadmap")
def roadmap(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    # Tenant dependency intentionally applies authentication/tenant validation
    # even though the engineering roadmap itself is repository-global.
    _ = tid
    return get_roadmap()


@router.get("/sourcing/status")
def get_sourcing_status(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    _ = tid
    return provider_status()


@router.post("/sourcing/search")
def post_sourcing_search(
    body: SourcingSearchRequest,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    _ = tid
    try:
        return search_sourcing_intelligence(
            body.keyword,
            suppliers=body.suppliers,
            min_price=body.min_price,
            moq=body.moq,
            limit_per_supplier=body.limit_per_supplier,
            trend_days=body.trend_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/sourcing/import")
def post_sourcing_import(
    body: SourcingImportRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = (tid, actor)
    try:
        result = import_sourcing_item(
            body.source,
            body.source_id,
            body.sell_price,
            body.ai_enhance,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result.get("status") == "error":
        raise HTTPException(status_code=422, detail=str(result.get("error") or "상품 가져오기 실패"))
    return result


@router.get("/seo")
def get_seo_board(
    platform: str = "",
    product_id: int = Query(default=0, ge=0),
    limit: int = Query(default=300, ge=1, le=2000),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return seo_board(
        tid,
        platform=platform,
        os_product_id=product_id or None,
        limit=limit,
    )


@router.post("/seo/audit")
def post_seo_audit(
    body: SeoAuditRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    platforms = [x for x in body.platforms if x in {"coupang", "smartstore"}]
    if not platforms:
        raise HTTPException(status_code=422, detail="진단할 판매채널이 필요합니다.")
    payload = {
        "tenant_id": tid,
        "os_product_ids": body.product_ids,
        "platforms": platforms,
        "deep": body.deep,
    }
    dedupe = f"seo_audit:{tid}:{','.join(map(str, sorted(body.product_ids)))}:{','.join(sorted(platforms))}:{int(body.deep)}"
    return enqueue_task(
        "seo_audit",
        payload,
        queue_name="auto",
        dedupe_key=dedupe,
    )


@router.post("/seo/sync-catalog")
def post_seo_sync_catalog(
    body: SeoCatalogSyncRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    platforms = [x for x in body.platforms if x in {"coupang", "smartstore"}]
    if not platforms:
        raise HTTPException(status_code=422, detail="동기화할 판매채널이 필요합니다.")
    return enqueue_task(
        "catalog_sync",
        {"tenant_id": tid, "platforms": platforms},
        queue_name="auto",
        dedupe_key=f"catalog_sync:{tid}:{','.join(sorted(platforms))}",
    )


@router.get("/operating-flow")
def get_operating_flow(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    _ = tid
    status = get_process_status()
    return {**status, "next_stage": get_next_stage(status)}


@router.post("/operating-flow/run-safe")
def post_operating_flow_run_safe(
    body: SafeOneclickRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = (tid, actor)
    return run_safe_oneclick(
        sync_marketplaces=body.sync_marketplaces,
        refresh_images=body.refresh_images,
    )


@router.get("/growth")
def get_growth_board(
    product_id: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return growth_board(
            tid,
            os_product_id=product_id or None,
            limit=limit,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/growth/workflows")
def post_growth_workflow(
    body: GrowthWorkflowRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    try:
        return create_growth_workflow(
            tid,
            os_product_id=body.os_product_id,
            target_platform=body.target_platform,
            destination_url=body.destination_url,
            cta_keyword=body.cta_keyword,
            threads_angle=body.threads_angle,
            threads_tone=body.threads_tone,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/growth/workflows/{workflow_id}/plan")
def post_growth_plan(
    workflow_id: int,
    body: GrowthPlanRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = (tid, actor)
    try:
        return plan_growth_workflow(workflow_id, force=body.force)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/products")
def get_products(
    status: str = "",
    keyword: str = "",
    channel: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = products(
        tid,
        status=status,
        keyword=keyword,
        channel=channel,
        limit=limit,
        offset=offset,
    )
    return CollectionResponse(items=rows, count=len(rows), limit=limit, offset=offset).model_dump()


@router.post("/products/bulk/price-proposals")
def bulk_product_price_proposals(
    body: BulkProductPriceProposalRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    try:
        return create_bulk_price_proposals(
            tenant_id=tid,
            product_ids=body.product_ids,
            requested_by=actor.email or actor.display_name or "product-workspace",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/product-mapping")
def get_product_mapping(
    status: str = "",
    keyword: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return supplier_mapping_board(
        tid,
        status=status,
        keyword=keyword,
        limit=limit,
        offset=offset,
    )


@router.get("/product-mapping/live-audit")
def get_supplier_live_audit(
    sample_limit: int = Query(default=15, ge=1, le=100),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    from app.os.supplier_live_audit import supplier_live_data_audit
    return supplier_live_data_audit(tenant_id=tid, sample_limit=sample_limit)


@router.get("/product-mapping/sync-history")
def get_supplier_sync_history(
    limit: int = Query(default=30, ge=1, le=100),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    from app.os.supplier_live_audit import supplier_sync_history
    return supplier_sync_history(tenant_id=tid, limit=limit)


@router.get("/product-mapping/auto-match/latest")
def get_latest_supplier_auto_match(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    with get_db() as db:
        row = (db.query(OSBackgroundTask)
               .filter_by(tenant_id=int(tid), task_type="supplier_auto_match")
               .order_by(OSBackgroundTask.id.desc()).first())
        if row is None:
            return {"task_id": None, "status": "not_started", "scanned": 0,
                    "linked": 0, "review": 0, "failed": 0, "items": []}
        try:
            result = json.loads(row.result_json or "{}")
        except ValueError:
            result = {}
        return {"task_id": row.id, "status": row.status,
                "error": str(row.error or "")[:500],
                "scanned": int(result.get("scanned", 0)),
                "linked": int(result.get("linked", 0)),
                "review": int(result.get("review", 0)),
                "failed": int(result.get("failed", 0)),
                "next_cursor": int(result.get("next_cursor", 0)),
                "dry_run": result.get("dry_run"),
                "items": result.get("items", [])[:25]}


@router.get("/product-mapping/review-queue")
def get_supplier_review_queue(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    from app.os.models import OSProduct, OSSupplier, OSSupplierOffer
    unresolved: dict[int, dict[str, Any]] = {}
    with get_db() as db:
        jobs = (db.query(OSBackgroundTask)
                .filter_by(tenant_id=int(tid), task_type="supplier_auto_match", status="succeeded")
                .order_by(OSBackgroundTask.id.desc()).limit(100).all())
        for job in jobs:
            try:
                result = json.loads(job.result_json or "{}")
            except (ValueError, TypeError):
                continue
            for row in result.get("items", []):
                if row.get("status") not in {"REVIEW", "ERROR"}:
                    continue
                pid = int(row.get("product_id") or 0)
                if not pid or pid in unresolved:
                    continue
                unresolved[pid] = {
                    "product_id": pid, "name": str(row.get("name") or "")[:400],
                    "status": row.get("status"),
                    "reason": ", ".join(str(x) for x in row.get("reasons", []))[:500],
                    "job_id": int(job.id),
                }
        ids = list(unresolved)
        if not ids:
            return {"count": 0, "items": []}
        active_ids = {int(x[0]) for x in (
            db.query(OSProduct.id)
            .filter(OSProduct.tenant_id == int(tid), OSProduct.id.in_(ids),
                    OSProduct.fulfillment_mode == "dropship").all()
        )}
        linked_ids = {int(x[0]) for x in (
            db.query(OSSupplierOffer.product_id)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(OSSupplierOffer.product_id.in_(ids),
                    OSSupplier.code.in_(supplier_codes()),
                    OSSupplierOffer.status == "active").distinct().all()
        )}
        items = [unresolved[pid] for pid in ids if pid in active_ids and pid not in linked_ids]
        return {"count": len(items), "items": items[:100]}


@router.post("/product-mapping/auto-match")
def post_supplier_auto_match(
    body: SupplierAutoMatchRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    selected = sorted(set(x.strip().lower() for x in body.supplier_codes))
    unsupported = set(selected) - set(supplier_codes())
    if unsupported:
        raise HTTPException(status_code=422, detail="지원하지 않는 공급처: " + ", ".join(sorted(unsupported)))
    return enqueue_task(
        "supplier_auto_match",
        {"tenant_id": tid, "limit": body.limit, "start_after": body.start_after,
         "dry_run": body.dry_run, "supplier_codes": selected,
         "candidates_per_supplier": body.candidates_per_supplier, "source": "manual"},
        dedupe_key=f"supplier_auto_match:manual:{tid}:{body.start_after}:{body.dry_run}",
    )


def _supplier_scheduler_status() -> dict[str, Any]:
    from app.os.commerce_automation_models import OSSchedulerRule
    from app.os.scheduler import ensure_default_scheduler_rules
    ensure_default_scheduler_rules()
    with get_db() as db:
        rows = db.query(OSSchedulerRule).filter(
            OSSchedulerRule.task_type.in_(["supplier_auto_match", "supplier_offer_sync"])
        ).all()
        return {
            row.task_type: {
                "enabled": bool(row.enabled),
                "interval_minutes": int(row.interval_minutes),
                "last_enqueued_at": row.last_enqueued_at.isoformat() if row.last_enqueued_at else None,
            }
            for row in rows
        }


@router.get("/product-mapping/automation")
def get_supplier_automation(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    _ = tid
    return _supplier_scheduler_status()


@router.post("/product-mapping/automation")
def update_supplier_automation(
    body: SupplierAutomationSettingsRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    from app.os.commerce_automation_models import OSSchedulerRule
    from app.os.scheduler import ensure_default_scheduler_rules
    _ = actor
    if tid != DEFAULT_TENANT_ID:
        raise HTTPException(status_code=403, detail="기본 작업공간 관리자만 스케줄을 변경할 수 있습니다.")
    ensure_default_scheduler_rules()
    config = {
        "supplier_auto_match": (body.auto_match_enabled, body.auto_match_interval_minutes),
        "supplier_offer_sync": (body.supplier_refresh_enabled, body.supplier_refresh_interval_minutes),
    }
    with get_db() as db:
        for task_type, (enabled, interval) in config.items():
            row = db.query(OSSchedulerRule).filter_by(task_type=task_type).first()
            if not row:
                raise HTTPException(status_code=409, detail=f"{task_type} 기본 스케줄 설정을 찾지 못했습니다.")
            if task_type == "supplier_offer_sync" and enabled and not row.enabled:
                # Web toggles cannot bypass the actual owner-PC supplier-API gate.
                proof = (db.query(OSAuditEvent)
                    .filter_by(tenant_id=int(tid), action="supplier.refresh.activation_gate.passed",
                               entity_type="scheduler_rule", entity_id=str(row.id))
                    .order_by(OSAuditEvent.id.desc()).first())
                checked_at = proof.created_at if proof else None
                if checked_at is not None and checked_at.tzinfo is None:
                    checked_at = checked_at.replace(tzinfo=timezone.utc)
                if checked_at is None or datetime.now(timezone.utc) - checked_at > timedelta(hours=24):
                    raise HTTPException(status_code=409,
                        detail="공급처 정기 동기화 활성화 전 운영 PC에서 공급처 API 실데이터 검증이 필요합니다. scripts/operational_rollout.ps1 -SkipDeploy -EnableScheduledSupplierRefresh 실행 후 다시 확인하세요.")
            row.enabled = enabled
            row.interval_minutes = interval
        db.commit()
    return _supplier_scheduler_status()


@router.get("/product-mapping/{product_id}/candidates")
def get_supplier_mapping_candidates(
    product_id: int,
    keyword: str = "",
    supplier: str = "",
    limit: int = Query(default=20, ge=1, le=50),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return search_supplier_candidates(
            tenant_id=tid,
            product_id=product_id,
            keyword=keyword,
            supplier_code=supplier,
            limit=limit,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/product-mapping/{product_id}/link")
def post_supplier_mapping_link(
    product_id: int,
    body: SupplierLinkRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    try:
        return link_supplier_candidate(
            tenant_id=tid,
            product_id=product_id,
            supplier_code=body.supplier_code,
            supplier_product_id=body.supplier_product_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/product-mapping/{product_id}/offers")
def get_supplier_offer_verification_board(
    product_id: int,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return supplier_offer_verification_board(
            tid,
            product_id=product_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/product-mapping/{product_id}/offers/{offer_id}/verify")
def post_supplier_offer_verification(
    product_id: int,
    offer_id: int,
    body: SupplierOfferVerificationRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    try:
        return update_supplier_offer_verification(
            tenant_id=tid,
            product_id=product_id,
            offer_id=offer_id,
            actor=actor.email or actor.display_name or "user",
            supply_price_krw=body.supply_price_krw,
            shipping_fee_krw=body.shipping_fee_krw,
            stock_qty=body.stock_qty,
            moq=body.moq,
            price_known=body.price_known,
            shipping_fee_known=body.shipping_fee_known,
            stock_known=body.stock_known,
            moq_known=body.moq_known,
            variant_identity_verified=body.variant_identity_verified,
            online_sale_allowed=body.online_sale_allowed,
            authenticity_evidence_available=body.authenticity_evidence_available,
            verification_source=body.verification_source,
            note=body.note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/products/{product_id}")
def get_product_detail(
    product_id: int,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return product_detail(tid, product_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.") from exc


@router.get("/products/{product_id}/fulfillment-profile")
def get_product_fulfillment_profile(
    product_id: int,
    variant_id: int | None = Query(default=None, gt=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return fulfillment_profile(
            tenant_id=tid,
            product_id=product_id,
            variant_id=variant_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/products/{product_id}/fulfillment-profile")
def set_product_fulfillment_profile(
    product_id: int,
    body: FulfillmentProfileRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    try:
        return update_fulfillment_profile(
            tenant_id=tid,
            product_id=product_id,
            fulfillment_mode=body.fulfillment_mode,
            variant_id=body.variant_id,
            unit_cost_krw=body.unit_cost_krw,
            shipping_cost_krw=body.shipping_cost_krw,
            stock_qty=body.stock_qty,
            unit_cost_known=body.unit_cost_known,
            shipping_cost_known=body.shipping_cost_known,
            stock_known=body.stock_known,
            lead_time_days=body.lead_time_days,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/orders")
def get_orders(
    status: str = "",
    keyword: str = "",
    platform: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = orders(
        tid,
        status=status,
        keyword=keyword,
        platform=platform,
        limit=limit,
        offset=offset,
    )
    return CollectionResponse(items=rows, count=len(rows), limit=limit, offset=offset).model_dump()


@router.get("/orders/sync/status")
def order_sync_status(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    from app.os.commerce_automation_models import OSSchedulerRule
    from app.os.connections import configured_order_channels
    from app.os.scheduler import DEFAULT_JOBS, _enabled

    defaults = DEFAULT_JOBS["order_sync"]
    with get_db() as db:
        rule = db.query(OSSchedulerRule).filter_by(task_type="order_sync").first()
        task_query = db.query(OSBackgroundTask).filter_by(task_type="order_sync", tenant_id=tid)
        latest = task_query.order_by(OSBackgroundTask.id.desc()).first()
        last_success = task_query.filter_by(status="succeeded").order_by(OSBackgroundTask.finished_at.desc()).first()
        result = json.loads(latest.result_json or "{}") if latest else {}
        return {
            "automatic": _enabled() and (rule.enabled if rule else True),
            "interval_minutes": rule.interval_minutes if rule else defaults["default_minutes"],
            "channels": configured_order_channels() if tid == DEFAULT_TENANT_ID else [],
            "latest": ({
                "id": latest.id, "status": latest.status,
                "error": (result.get("order_sync_message") or "주문 동기화에 실패했습니다. 다시 시도하거나 작업 내역을 확인하세요.")
                if latest.status == "failed" else "",
                "new": result.get("bridge", {}).get("new_order_items", 0),
                "collected": {
                    code: (result.get("orders") or {}).get(code, {}).get("collected", 0)
                    for code in ("coupang", "smartstore")
                    if (result.get("orders") or {}).get(code) and not result["orders"][code].get("skipped")
                },
            } if latest else None),
            "last_success_at": last_success.finished_at.replace(tzinfo=timezone.utc)
            if last_success and last_success.finished_at else None,
        }


@router.post("/orders/collect")
def queue_order_collection(
    body: OrderSyncRequest = OrderSyncRequest(),
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    from app.os.connections import configured_order_channels

    if tid != DEFAULT_TENANT_ID:
        raise HTTPException(status_code=403, detail="기본 작업공간에서 주문을 동기화하세요.")
    channels = configured_order_channels()
    if not channels:
        raise HTTPException(status_code=409, detail="연동 화면에서 쿠팡 또는 스마트스토어 주문 API를 먼저 설정하세요.")
    return enqueue_task(
        "order_sync",
        {"tenant_id": tid, "hours": body.hours, "channels": channels, "source": "manual"},
        dedupe_key=f"order_sync:manual:{tid}:{body.hours}:{','.join(channels)}",
    )


@router.post("/orders/bulk/shipment-hold")
def bulk_order_shipment_hold(
    body: BulkShipmentHoldRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    return set_shipment_hold(
        body.order_item_ids,
        hold=body.hold,
        reason=body.reason,
        tenant_id=tid,
        actor=actor.email or actor.display_name or "operator",
    )


@router.post("/orders/reconcile-mappings")
def reconcile_order_mappings(
    body: OrderMappingReconcileRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return reconcile_order_item_mappings(tenant_id=tid, limit=body.limit)


@router.get("/orders/{order_id}")
def get_order_detail(
    order_id: int,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return order_detail(tid, order_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다.") from exc


@router.get("/fulfillment")
def get_fulfillment(
    limit: int = Query(default=300, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return fulfillment_board(tid, limit=limit)


@router.post("/fulfillment/order-items/{order_item_id}/prepare")
def prepare_fulfillment(
    order_item_id: int,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    result = request_order_fulfillment(
        order_item_id,
        actor=actor.email or actor.display_name or "operator",
        tenant_id=tid,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result)
    return result


@router.post("/fulfillment/{fulfillment_id}/tracking")
def register_internal_fulfillment_tracking(
    fulfillment_id: int,
    body: FulfillmentTrackingRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    try:
        return register_non_dropship_tracking(
            tenant_id=tid,
            fulfillment_id=fulfillment_id,
            delivery_company=body.delivery_company,
            tracking_number=body.tracking_number,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/inventory")
def get_inventory(
    keyword: str = "",
    risk: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return inventory_board(
        tid,
        keyword=keyword,
        risk=risk,
        limit=limit,
        offset=offset,
    )


@router.post("/inventory/bulk/policies")
def bulk_inventory_policies(
    body: BulkInventoryPolicyRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    try:
        return update_inventory_policies(
            tenant_id=tid,
            product_ids=body.product_ids,
            actor=actor.email or actor.display_name or "inventory-workspace",
            safety_stock=body.safety_stock,
            reserved_qty=body.reserved_qty,
            auto_soldout=body.auto_soldout,
            sellable=body.sellable,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/inventory/bulk/stock-proposals")
def bulk_inventory_stock_proposals(
    body: BulkInventoryStockProposalRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    try:
        return create_inventory_stock_proposals(
            tenant_id=tid,
            product_ids=body.product_ids,
            requested_by=actor.email or actor.display_name or "inventory-workspace",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/settlement")
def get_settlement(
    keyword: str = "",
    platform: str = "",
    status: str = "",
    risk: str = "",
    completeness: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return settlement_board(
        tid,
        keyword=keyword,
        platform=platform,
        status=status,
        risk=risk,
        completeness=completeness,
        limit=limit,
        offset=offset,
    )


@router.get("/settlement/ad-cost-facts")
def get_ad_cost_facts(
    limit: int = Query(default=200, ge=1, le=1000),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return ad_cost_fact_status(tenant_id=tid, limit=limit)


@router.post("/settlement/ad-cost-facts")
def import_ad_cost_facts(
    body: AdCostFactBatchRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    try:
        return ingest_ad_cost_facts(
            tenant_id=tid,
            facts=[row.model_dump() for row in body.facts],
            reconcile=body.reconcile,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/settlement/ad-cost-facts/reconcile")
def reconcile_imported_ad_cost_facts(
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return {
        "ok": True,
        **reconcile_ad_cost_facts(tenant_id=tid),
    }


@router.post("/settlement/{settlement_line_id}/ad-attribution")
def set_settlement_ad_attribution(
    settlement_line_id: int,
    body: SettlementAdAttributionRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    with get_db() as db:
        line = db.query(OSSettlementLine).filter(
            OSSettlementLine.id == int(settlement_line_id),
            OSSettlementLine.tenant_id == int(tid),
        ).first()
        if line is None:
            raise HTTPException(status_code=404, detail="정산 원장을 찾을 수 없습니다.")
        try:
            apply_ad_cost_attribution(
                db,
                line,
                status=body.status,
                ad_cost_krw=body.ad_cost_krw,
                source_ref=body.source_ref,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        db.commit()
        return {
            "ok": True,
            "settlement_line_id": int(line.id),
            "ad_cost_krw": int(line.ad_cost_krw or 0),
            "ad_cost_attribution_status": str(line.ad_cost_attribution_status or ""),
            "settlement_stage": str(line.settlement_stage or ""),
            "is_finalized": bool(line.is_finalized),
            "finalized_at": line.finalized_at,
        }


@router.get("/pricing")
def get_pricing(
    keyword: str = "",
    platform: str = "",
    risk: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return pricing_board(
        tid,
        keyword=keyword,
        platform=platform,
        risk=risk,
        limit=limit,
        offset=offset,
    )


@router.post("/pricing/bulk/price-proposals")
def bulk_pricing_price_proposals(
    body: BulkListingPriceProposalRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    try:
        return create_listing_price_proposals(
            tenant_id=tid,
            listing_ids=body.listing_ids,
            requested_by=actor.email or actor.display_name or "pricing-workspace",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/automation/catalog")
def get_automation_catalog(
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    _ = tid
    return workflow_builder_catalog()


@router.get("/automation")
def get_automation(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    return automation_board(tid)


@router.post("/automation/rules")
def create_automation_rule(
    body: WorkflowRuleRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("workflow.manage")),
) -> dict[str, Any]:
    try:
        return save_automation_rule(
            tenant_id=tid,
            name=body.name,
            trigger_type=body.trigger_type,
            conditions=body.conditions,
            actions=body.actions,
            description=body.description,
            risk_mode=body.risk_mode,
            enabled=body.enabled,
            priority=body.priority,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/automation/rules/{rule_id}")
def update_automation_rule(
    rule_id: int,
    body: WorkflowRuleRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("workflow.manage")),
) -> dict[str, Any]:
    try:
        return save_automation_rule(
            tenant_id=tid,
            rule_id=rule_id,
            name=body.name,
            trigger_type=body.trigger_type,
            conditions=body.conditions,
            actions=body.actions,
            description=body.description,
            risk_mode=body.risk_mode,
            enabled=body.enabled,
            priority=body.priority,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Workflow rule을 찾을 수 없습니다.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/automation/rules/{rule_id}/enabled")
def set_rule_enabled(
    rule_id: int,
    body: WorkflowEnabledRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("workflow.manage")),
) -> dict[str, Any]:
    try:
        return set_automation_rule_enabled(tid, rule_id, body.enabled)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Workflow rule을 찾을 수 없습니다.") from exc


@router.post("/automation/events/evaluate")
def evaluate_automation_event(
    body: WorkflowEventRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("workflow.manage")),
) -> dict[str, Any]:
    try:
        return process_automation_event(
            tenant_id=tid,
            event_type=body.event_type,
            facts=body.facts,
            source_event_id="api-manual",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/operations/guardrails")
def get_dangerous_guardrails(
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return guardrail_status(tenant_id=tid)


@router.post("/pricing/simulate")
def simulate_pricing(
    body: ProfitSimulationRequest,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    try:
        return simulate_listing(
            tenant_id=tid,
            listing_id=body.listing_id,
            sale_price_krw=body.sale_price_krw,
            target_margin_bps=body.target_margin_bps,
            return_rate_bps=body.return_rate_bps,
            return_cost_per_return_krw=body.return_cost_per_return_krw,
            ad_cost_krw=body.ad_cost_krw,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/automation/shadow/evaluate")
def shadow_evaluate(
    body: ShadowActionRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return evaluate_shadow_action(
        tenant_id=tid,
        action_type=body.action_type,
        payload=body.payload,
    )


@router.post("/suppliers/{code}/probe")
def probe_supplier_connection(
    code: str,
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    from app.os.connections import probe_supplier_api

    try:
        return probe_supplier_api(code)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/suppliers/sync-linked")
def sync_linked_suppliers(
    body: SupplierSyncRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    codes = sorted({
        str(code or "").strip().lower()
        for code in body.supplier_codes
        if str(code or "").strip().lower() in supplier_codes()
    })
    if not codes:
        raise HTTPException(status_code=422, detail="동기화할 지원 공급처가 없습니다.")
    minute = int(datetime.now(timezone.utc).timestamp()) // 60
    return enqueue_task(
        "supplier_offer_sync",
        {
            "tenant_id": tid,
            "supplier_codes": codes,
            "limit": body.limit,
            "create_failover_proposals": body.create_failover_proposals,
        },
        queue_name="auto",
        dedupe_key=f"supplier_offer_sync:{tid}:{','.join(codes)}:{body.limit}:{body.create_failover_proposals}:{minute}",
    )


@router.post("/suppliers/failover/evaluate")
def supplier_failover_evaluate(
    body: SupplierFailoverRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return evaluate_supplier_failover(
        tenant_id=tid,
        listing_variant_id=body.listing_variant_id,
        create_proposals=body.create_proposals,
        limit=body.limit,
    )


@router.post("/learning/refresh")
def refresh_learning(
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operate")),
) -> dict[str, Any]:
    _ = actor
    return refresh_profit_learning_signals(tenant_id=tid)


@router.get("/learning/products/{product_id}")
def get_learning_profile(
    product_id: int,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return learning_profile(tenant_id=tid, product_id=product_id)


@router.get("/integrations/settings")
def get_integration_settings(
    actor: AuthActor = Depends(require_permission("integrations.manage")),
) -> dict[str, Any]:
    from app.os.connections import connection_settings_view

    if actor.tenant_id != DEFAULT_TENANT_ID:
        raise HTTPException(status_code=403, detail="기본 작업공간에서 연동을 설정하세요.")
    return connection_settings_view()


@router.put("/integrations/settings/{code}")
def put_integration_settings(
    code: str,
    body: IntegrationSettingsRequest,
    actor: AuthActor = Depends(require_permission("integrations.manage")),
) -> dict[str, Any]:
    from app.os.connections import update_connection_settings
    from app.security.data_protection import EncryptionKeyUnavailable
    from app.security.integration_settings import FIELDS

    if actor.tenant_id != DEFAULT_TENANT_ID:
        raise HTTPException(status_code=403, detail="기본 작업공간에서 연동을 설정하세요.")
    if code not in FIELDS:
        raise HTTPException(status_code=404, detail="연동 서비스를 찾을 수 없습니다.")
    try:
        update_connection_settings(code, body.values, body.remove)
    except EncryptionKeyUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


@router.post("/integrations/marketplaces/{code}/probe")
def probe_marketplace(
    code: str,
    actor: AuthActor = Depends(require_permission("integrations.manage")),
) -> dict[str, Any]:
    from app.os.connections import probe_marketplace_orders

    if actor.tenant_id != DEFAULT_TENANT_ID:
        raise HTTPException(status_code=403, detail="기본 작업공간에서 연동을 확인하세요.")
    if code not in {"coupang", "smartstore"}:
        raise HTTPException(status_code=404, detail="판매채널을 찾을 수 없습니다.")
    return probe_marketplace_orders(code)


@router.get("/integrations")
def get_integrations(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    return integration_board(tid)


@router.get("/ai/operations")
def get_ai_operations(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    return ai_operations_board(tid)


@router.post("/ai/agent/query")
def query_ai_agent(
    body: AIAgentQueryRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(current_actor),
) -> dict[str, Any]:
    try:
        return query_operations_conversation(
            tenant_id=tid,
            query=body.query,
            conversation_id=body.conversation_id,
            user_id=actor.user_id,
            limit=body.limit,
            allow_actions=actor.can("operate"),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/ai/agent/conversations/{conversation_id}")
def get_ai_agent_conversation(
    conversation_id: str,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(current_actor),
) -> dict[str, Any]:
    try:
        return conversation_view(
            tenant_id=tid,
            conversation_key=conversation_id,
            user_id=actor.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/approvals")
def get_approvals(
    status: str = Query(default="pending"),
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = approvals(tid, status=status, limit=limit)
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()


@router.post("/approvals/{approval_id}/decision")
def decide(
    approval_id: int,
    body: ApprovalDecisionRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("approve")),
) -> dict[str, Any]:
    _require_tenant_approval(approval_id, tid)
    result = decide_approval(approval_id, approve=body.approve, actor=actor.email or body.actor, tenant_id=tid)
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error") or "승인 처리 실패")
    return result


@router.post("/approvals/{approval_id}/execute")
def execute_approved_action(
    approval_id: int,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("approve")),
) -> dict[str, Any]:
    _require_tenant_approval(approval_id, tid)
    try:
        return stage_approved_action(
            tenant_id=tid,
            approval_id=approval_id,
            actor=actor.email or "user",
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/commands/listing-publish/{approval_id}", response_model=CommandReceipt)
def command_listing_publish(
    approval_id: int,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("approve")),
) -> dict[str, Any]:
    approval = _require_tenant_approval(approval_id, tid)
    if approval.action_type != "marketplace.publish":
        raise HTTPException(status_code=409, detail="상품등록 승인 요청이 아닙니다.")
    if approval.status != "approved":
        raise HTTPException(status_code=409, detail=f"승인 완료 후 실행할 수 있습니다: {approval.status}")
    result = stage_command(
        tenant_id=tid,
        event_type="marketplace.listing.publish",
        aggregate_type="approval",
        aggregate_id=approval_id,
        payload={"approval_id": approval_id},
        event_key=f"tenant:{tid}:marketplace.listing.publish:approval:{approval_id}",
    )
    return result


@router.post("/commands/supplier-order/{approval_id}", response_model=CommandReceipt)
def command_supplier_order(
    approval_id: int,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("approve")),
) -> dict[str, Any]:
    approval = _require_tenant_approval(approval_id, tid)
    if approval.action_type != "supplier.order":
        raise HTTPException(status_code=409, detail="공급처 발주 승인 요청이 아닙니다.")
    if approval.status != "approved":
        raise HTTPException(status_code=409, detail=f"승인 완료 후 실행할 수 있습니다: {approval.status}")
    result = stage_command(
        tenant_id=tid,
        event_type="supplier.order.create",
        aggregate_type="approval",
        aggregate_id=approval_id,
        payload={"approval_id": approval_id},
        event_key=f"tenant:{tid}:supplier.order.create:approval:{approval_id}",
    )
    return result


@router.get("/operations/runtime")
def get_operations_runtime(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    _ = tid
    return get_runtime_health()


@router.get("/operations/briefing")
def get_operations_briefing(
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return operations_briefing(tenant_id=tid)


@router.get("/operations/observability")
def get_operations_observability(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    _ = tid
    return observability_status("autoseller-api")


@router.get("/operations/release-readiness")
def get_release_readiness(
    strict: bool = Query(default=False),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return get_production_readiness(tid, strict=strict)


@router.get("/operations/tasks/diagnostics")
def get_task_journal_diagnostics(
    limit: int = Query(default=25, ge=1, le=50),
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operations.recover")),
) -> dict[str, Any]:
    from app.os.task_recovery import task_journal_diagnostics
    _ = actor
    return task_journal_diagnostics(tenant_id=tid, limit=limit)


@router.post("/operations/tasks/prune-missing-failed-registry")
def prune_missing_failed_registry(
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operations.recover")),
) -> dict[str, Any]:
    from app.os.task_recovery import prune_missing_failed_registry_entries
    _ = tid, actor
    # Removes only dangling Redis failed-registry pointers; never deletes
    # actual jobs, historical DB records or retries dangerous operations.
    return prune_missing_failed_registry_entries(max_per_queue=500)


@router.post("/operations/tasks/recover-safe")
def recover_safe_tasks(
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operations.recover")),
) -> dict[str, Any]:
    try:
        result = recover_stale_safe_tasks(tenant_id=tid)
        return {"ok": True, "tenant_id": tid, **result}
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"안전 작업 복구 실패: {type(exc).__name__}: {exc}",
        ) from exc


@router.get("/jobs")
def get_jobs(
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = jobs(tid, limit=limit)
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()


@router.post("/operations/outbox/{event_id}/retry")
def retry_dead_outbox(
    event_id: int,
    body: OutboxRetryRequest,
    tid: int = Depends(tenant_id),
    actor: AuthActor = Depends(require_permission("operations.recover")),
) -> dict[str, Any]:
    try:
        return retry_dead_outbox_event(
            tenant_id=tid,
            event_id=event_id,
            actor=actor.email or body.actor,
            extra_attempts=body.extra_attempts,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/outbox")
def get_outbox(
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = outbox_events(tid, limit=limit)
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()


@router.get("/state-transitions")
def get_state_transitions(
    entity_type: str = "",
    entity_id: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = transitions(
        tid,
        entity_type=entity_type,
        entity_id=entity_id,
        limit=limit,
    )
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()
