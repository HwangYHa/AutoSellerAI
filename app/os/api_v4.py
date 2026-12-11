"""Stable tenant-aware HTTP contract for AutoSellerAI Commerce OS v4."""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import get_db
from app.integrations.marketplaces import list_marketplace_adapters
from app.os.approvals import decide_approval
from app.os.commands import COMMAND_ROUTES, stage_command
from app.os.models import OSApprovalRequest
from app.os.live_ops_read_model import fulfillment_board, inventory_board, pricing_board, settlement_board
from app.os.read_model_v4 import (
    approvals,
    jobs,
    orders,
    outbox_events,
    overview,
    products,
    require_active_tenant,
    transitions,
)
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.tasks import TASK_DEFAULT_QUEUES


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


class SafeTaskRequest(BaseModel):
    task_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    dedupe_key: str = ""


def tenant_id(
    x_autoseller_tenant: int | None = Header(
        default=None,
        alias="X-AutoSeller-Tenant",
    ),
) -> int:
    tid = int(x_autoseller_tenant or DEFAULT_TENANT_ID)
    try:
        require_active_tenant(tid)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Tenant를 찾을 수 없습니다.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return tid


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


@router.get("/meta", response_model=ApiMeta)
def meta(tid: int = Depends(tenant_id)) -> ApiMeta:
    return ApiMeta(
        tenant_id=tid,
        marketplaces=list_marketplace_adapters(),
        command_types=sorted(COMMAND_ROUTES),
        queues=sorted(set(TASK_DEFAULT_QUEUES.values())),
    )


@router.get("/overview")
def get_overview(tid: int = Depends(tenant_id)) -> dict[str, Any]:
    return overview(tid)


@router.get("/products")
def get_products(
    status: str = "",
    keyword: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = products(tid, status=status, keyword=keyword, limit=limit, offset=offset)
    return CollectionResponse(items=rows, count=len(rows), limit=limit, offset=offset).model_dump()


@router.get("/orders")
def get_orders(
    status: str = "",
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = orders(tid, status=status, limit=limit, offset=offset)
    return CollectionResponse(items=rows, count=len(rows), limit=limit, offset=offset).model_dump()


@router.get("/fulfillment")
def get_fulfillment(
    limit: int = Query(default=300, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return fulfillment_board(tid, limit=limit)


@router.get("/inventory")
def get_inventory(
    limit: int = Query(default=300, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return inventory_board(tid, limit=limit)


@router.get("/settlement")
def get_settlement(
    limit: int = Query(default=300, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return settlement_board(tid, limit=limit)


@router.get("/pricing")
def get_pricing(
    limit: int = Query(default=300, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    return pricing_board(tid, limit=limit)


@router.get("/approvals")
def get_approvals(
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = approvals(tid, limit=limit)
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()


@router.post("/approvals/{approval_id}/decision")
def decide(
    approval_id: int,
    body: ApprovalDecisionRequest,
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    _require_tenant_approval(approval_id, tid)
    result = decide_approval(approval_id, approve=body.approve, actor=body.actor)
    if not result.get("ok"):
        raise HTTPException(status_code=409, detail=result.get("error") or "승인 처리 실패")
    return result


@router.post("/commands/listing-publish/{approval_id}", response_model=CommandReceipt)
def command_listing_publish(
    approval_id: int,
    tid: int = Depends(tenant_id),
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


@router.get("/jobs")
def get_jobs(
    limit: int = Query(default=100, ge=1, le=500),
    tid: int = Depends(tenant_id),
) -> dict[str, Any]:
    rows = jobs(tid, limit=limit)
    return CollectionResponse(items=rows, count=len(rows), limit=limit).model_dump()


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
