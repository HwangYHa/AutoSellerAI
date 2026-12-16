"""Safe bulk proposal helpers for the PlayAuto-style product workspace.

Bulk UI actions never mutate marketplaces directly. They only create durable
approval-required proposals that continue through Approval -> Outbox -> Queue.
"""
from __future__ import annotations

from typing import Any

from app.os.automation_engine import create_ai_action_proposal
from app.os.live_ops_read_model import pricing_board


def create_bulk_price_proposals(
    *,
    tenant_id: int,
    product_ids: list[int],
    requested_by: str = "product-workspace",
) -> dict[str, Any]:
    tid = int(tenant_id)
    selected = sorted({int(value) for value in product_ids if int(value) > 0})
    if not selected:
        raise ValueError("하나 이상의 상품을 선택해주세요.")
    if len(selected) > 200:
        raise ValueError("한 번에 최대 200개 상품까지 처리할 수 있습니다.")

    board = pricing_board(tid, limit=2000, product_ids=selected)
    candidates = [
        row for row in board["items"]
        if int(row.get("product_id") or 0) in selected
        and bool(row.get("cost_verified"))
        and str(row.get("risk") or "") in {"NEGATIVE", "BELOW_TARGET"}
        and int(row.get("recommended_price_krw") or 0) > 0
        and int(row.get("recommended_price_krw") or 0) != int(row.get("sale_price_krw") or 0)
        and str(row.get("external_product_id") or "")
    ]

    proposals: list[dict[str, Any]] = []
    for row in candidates:
        recommended = int(row["recommended_price_krw"])
        proposal = create_ai_action_proposal(
            tenant_id=tid,
            proposal_key=f"product-workspace:price:{row['listing_id']}:{recommended}",
            source=requested_by,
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
                "listing_id": int(row["listing_id"]),
                "product_id": int(row["product_id"]),
                "sku": str(row.get("sku") or ""),
                "product_name": str(row.get("product_name") or ""),
                "platform": str(row.get("platform") or ""),
                "current_price_krw": int(row.get("sale_price_krw") or 0),
                "recommended_price_krw": int(row.get("recommended_price_krw") or 0),
                "estimated_margin_rate": float(row.get("estimated_margin_rate") or 0),
                "risk": str(row.get("risk") or ""),
                "supply_price_krw": int(row.get("supply_price_krw") or 0),
                "supplier_shipping_krw": int(row.get("supplier_shipping_krw") or 0),
                "estimated_fee_rate": float(row.get("estimated_fee_rate") or 0),
                "target_margin_rate": float(row.get("target_margin_rate") or 0),
                "bulk_selection_size": len(selected),
            },
            risk_level="high",
            status="approval_required",
        )
        proposals.append(proposal)

    return {
        "ok": True,
        "selected_products": len(selected),
        "eligible_listings": len(candidates),
        "proposal_count": len(proposals),
        "proposal_ids": [int(row["id"]) for row in proposals],
        "approval_ids": [
            int(row["approval_id"])
            for row in proposals
            if row.get("approval_id")
        ],
        "skipped_products": max(0, len(selected) - len({int(row["product_id"]) for row in candidates})),
        "marketplace_mutations_performed": 0,
    }



def create_listing_price_proposals(
    *,
    tenant_id: int,
    listing_ids: list[int],
    requested_by: str = "pricing-workspace",
) -> dict[str, Any]:
    tid = int(tenant_id)
    selected = sorted({int(value) for value in listing_ids if int(value) > 0})
    if not selected:
        raise ValueError("하나 이상의 Listing을 선택해주세요.")
    if len(selected) > 200:
        raise ValueError("한 번에 최대 200개 Listing까지 처리할 수 있습니다.")

    board = pricing_board(tid, limit=2000, listing_ids=selected)
    rows_by_id = {int(row["listing_id"]): row for row in board["items"]}
    candidates = [
        rows_by_id[listing_id]
        for listing_id in selected
        if listing_id in rows_by_id
        and bool(rows_by_id[listing_id].get("proposal_eligible"))
        and bool(rows_by_id[listing_id].get("cost_verified"))
    ]

    proposals: list[dict[str, Any]] = []
    for row in candidates:
        recommended = int(row["recommended_price_krw"])
        proposal = create_ai_action_proposal(
            tenant_id=tid,
            proposal_key=f"pricing-workspace:price:{row['listing_id']}:{recommended}",
            source=requested_by,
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
                "listing_id": int(row["listing_id"]),
                "product_id": int(row["product_id"]),
                "offer_id": int(row["offer_id"]) if row.get("offer_id") else None,
                "supplier_code": str(row.get("supplier_code") or ""),
                "verification_source": str(row.get("verification_source") or ""),
                "sku": str(row.get("sku") or ""),
                "product_name": str(row.get("product_name") or ""),
                "platform": str(row.get("platform") or ""),
                "current_price_krw": int(row.get("sale_price_krw") or 0),
                "recommended_price_krw": recommended,
                "uncapped_target_price_krw": int(row.get("uncapped_target_price_krw") or 0),
                "recommendation_capped": bool(row.get("recommendation_capped")),
                "max_price_increase_rate": float(row.get("max_price_increase_rate") or 0),
                "estimated_margin_rate": float(row.get("estimated_margin_rate") or 0),
                "risk": str(row.get("risk") or ""),
                "cost_verified": bool(row.get("cost_verified")),
                "supply_price_krw": int(row.get("supply_price_krw") or 0),
                "supplier_shipping_krw": int(row.get("supplier_shipping_krw") or 0),
                "estimated_fee_rate": float(row.get("estimated_fee_rate") or 0),
                "target_margin_rate": float(row.get("target_margin_rate") or 0),
                "bulk_selection_size": len(selected),
            },
            risk_level="high",
            status="approval_required",
        )
        proposals.append(proposal)

    return {
        "ok": True,
        "selected_listings": len(selected),
        "eligible_listings": len(candidates),
        "proposal_count": len(proposals),
        "proposal_ids": [int(row["id"]) for row in proposals],
        "approval_ids": [
            int(row["approval_id"])
            for row in proposals
            if row.get("approval_id")
        ],
        "skipped_listings": len(selected) - len(candidates),
        "marketplace_mutations_performed": 0,
    }
