"""Approval-gated paid AI execution.

Any external billable image generation must traverse:
Approval -> Transactional Outbox -> dangerous RQ -> seller-dangerous-worker.
"""
from __future__ import annotations

import json
from typing import Any

from app.db import get_db
from app.os.approvals import execute_idempotent, request_approval
from app.os.models import OSApprovalRequest
from app.os.schema import ensure_os_schema


PAID_IMAGE_ACTION = "ai.image.generate"


def request_paid_image_generation(
    *,
    tenant_id: int,
    product: dict[str, Any],
    generation_type: str,
    reference_url: str = "",
    style: str = "marketplace",
    count: int | None = None,
    requested_by: str = "user",
) -> dict[str, Any]:
    kind = str(generation_type or "").strip().lower()
    if kind not in {"thumbnail", "detail"}:
        raise ValueError("generation_type은 thumbnail 또는 detail 이어야 합니다.")
    product_id = int(product.get("id") or 0)
    if product_id <= 0:
        raise ValueError("유료 AI 생성에는 상품 ID가 필요합니다.")

    payload = {
        "generation_type": kind,
        "product": dict(product),
        "reference_url": str(reference_url or ""),
        "style": str(style or "marketplace"),
        "count": int(count) if count is not None else None,
    }
    label = "상품 썸네일" if kind == "thumbnail" else "상세페이지 이미지"
    return request_approval(
        tenant_id=int(tenant_id),
        action_type=PAID_IMAGE_ACTION,
        entity_type="product",
        entity_id=product_id,
        payload=payload,
        summary=f"유료 AI {label} 생성 · {str(product.get('name') or product_id)[:180]}",
        risk_level="high",
        requested_by=requested_by,
        ttl_minutes=60,
    )


def execute_paid_image_generation(
    approval_id: int,
    *,
    tenant_id: int,
    actor: str = "worker",
) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        approval = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.id == int(approval_id),
            OSApprovalRequest.tenant_id == tid,
        ).first()
        if approval is None:
            return {"ok": False, "error": "유료 AI 생성 승인 요청을 찾을 수 없습니다."}
        if approval.action_type != PAID_IMAGE_ACTION:
            return {"ok": False, "error": "유료 AI 이미지 생성 승인 요청이 아닙니다."}
        if approval.status not in {"approved", "consumed"}:
            return {"ok": False, "error": f"먼저 승인해야 합니다. 현재 상태: {approval.status}"}
        try:
            payload = json.loads(approval.payload_json or "{}")
        except Exception:
            return {"ok": False, "error": "승인 payload가 손상되었습니다."}

    kind = str(payload.get("generation_type") or "").strip().lower()
    product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
    reference_url = str(payload.get("reference_url") or "")
    style = str(payload.get("style") or "marketplace")
    count = payload.get("count")
    product_id = int(product.get("id") or 0)
    if kind not in {"thumbnail", "detail"} or product_id <= 0:
        return {"ok": False, "error": "유료 AI 생성 payload가 올바르지 않습니다."}

    def executor() -> dict[str, Any]:
        if kind == "thumbnail":
            from app.media.thumbnail import generate_thumbnail
            result = generate_thumbnail(
                product,
                reference_url=reference_url,
                style=style,
                _approved_paid_execution=True,
            )
            return {
                "generation_type": "thumbnail",
                "product_id": product_id,
                "local_path": result.local_path,
                "public_url": result.public_url,
                "prompt": result.prompt,
                "model": result.model,
            }

        from app.media.ai_detail_page import generate_detail_images
        rows = generate_detail_images(
            product,
            count=int(count) if count is not None else None,
            reference_url=reference_url,
            _approved_paid_execution=True,
        )
        return {
            "generation_type": "detail",
            "product_id": product_id,
            "count": len(rows),
            "images": [
                {
                    "local_path": row.local_path,
                    "public_url": row.public_url,
                    "prompt": row.prompt,
                    "role": row.role,
                }
                for row in rows
            ],
        }

    return execute_idempotent(
        tenant_id=tid,
        action_type=PAID_IMAGE_ACTION,
        entity_type="product",
        entity_id=product_id,
        payload=payload,
        executor=executor,
        approval_id=int(approval_id),
        require_approval=True,
        actor=actor,
        correlation_id=str(getattr(approval, "correlation_id", "") or ""),
    )
