"""Read/write facade for migrating legacy product-growth tooling into Commerce OS v4.

The legacy growth stack is keyed by app.db.Product, while Commerce OS v4 exposes
OSProduct.  This module resolves the relationship by SKU so Next.js can use the
canonical OS product id without assuming both tables share primary keys.
"""
from __future__ import annotations

from typing import Any

from app.db import Product, get_db
from app.os.models import OSProduct
from app.orchestration.campaign_director import build_campaign_plan, get_campaign_plan
from app.orchestration.product_growth import create_workflow, list_workflows, workflow_to_dict
from app.social.threads.profit_feedback import profit_dashboard


def _resolve_legacy_product(tenant_id: int, os_product_id: int) -> Product:
    with get_db() as db:
        os_product = (
            db.query(OSProduct)
            .filter(
                OSProduct.id == int(os_product_id),
                OSProduct.tenant_id == int(tenant_id),
            )
            .first()
        )
        if not os_product:
            raise LookupError("Commerce OS 상품을 찾을 수 없습니다.")
        legacy = db.query(Product).filter(Product.sku == os_product.sku).first()
        if not legacy:
            raise LookupError("연결된 기존 상품 레코드를 찾을 수 없습니다.")
        db.expunge(legacy)
        return legacy


def growth_board(
    tenant_id: int,
    *,
    os_product_id: int | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    legacy_product_id: int | None = None
    product_link: dict[str, Any] | None = None
    if os_product_id:
        legacy = _resolve_legacy_product(tenant_id, int(os_product_id))
        legacy_product_id = int(legacy.id)
        product_link = {
            "os_product_id": int(os_product_id),
            "legacy_product_id": int(legacy.id),
            "sku": legacy.sku,
            "name": legacy.name,
        }

    workflows = list_workflows(limit=max(1, min(int(limit), 200)), product_id=legacy_product_id)
    states = []
    for row in workflows:
        try:
            states.append(workflow_to_dict(row))
        except Exception as exc:
            states.append({
                "id": int(row.id),
                "product_id": int(row.product_id),
                "campaign_key": str(row.campaign_key or ""),
                "status": "error",
                "error": str(exc)[:300],
            })

    profit = profit_dashboard(limit=200)
    profit_items = list(profit.get("items", []))
    if legacy_product_id is not None:
        profit_items = [
            item for item in profit_items
            if int(item.get("product_id") or 0) == int(legacy_product_id)
        ]
    campaign_profit: dict[str, dict[str, Any]] = {}
    for item in profit_items:
        key = str(item.get("campaign_key") or "")
        if not key:
            continue
        bucket = campaign_profit.setdefault(
            key,
            {"clicks": 0, "orders": 0, "revenue": 0.0, "net_profit": 0.0},
        )
        bucket["clicks"] += int(item.get("clicks") or 0)
        bucket["orders"] += int(item.get("orders") or 0)
        bucket["revenue"] += float(item.get("revenue") or 0)
        bucket["net_profit"] += float(item.get("net_profit") or 0)

    for state in states:
        state["profit"] = campaign_profit.get(
            str(state.get("campaign_key") or ""),
            {"clicks": 0, "orders": 0, "revenue": 0.0, "net_profit": 0.0},
        )
        try:
            state["director_plan"] = get_campaign_plan(int(state["id"]))
        except Exception:
            state["director_plan"] = None

    return {
        "ok": True,
        "product_link": product_link,
        "metrics": {
            "workflows": len(states),
            "drafts": sum(len(x.get("drafts") or []) for x in states),
            "scheduled": sum(len(x.get("schedules") or []) for x in states),
            "published": sum(int((x.get("performance") or {}).get("published_posts") or 0) for x in states),
            "attributed_orders": sum(int((x.get("performance") or {}).get("attributed_orders") or 0) for x in states),
            "attributed_revenue": sum(float((x.get("performance") or {}).get("attributed_revenue") or 0) for x in states),
        },
        "profit": {
            "total_net_profit": sum(float(item.get("net_profit") or 0) for item in profit_items),
            "total_revenue": sum(float(item.get("revenue") or 0) for item in profit_items),
            "total_clicks": sum(int(item.get("clicks") or 0) for item in profit_items),
            "total_orders": sum(int(item.get("orders") or 0) for item in profit_items),
        },
        "workflows": states,
    }


def create_growth_workflow(
    tenant_id: int,
    *,
    os_product_id: int,
    target_platform: str,
    destination_url: str = "",
    cta_keyword: str = "",
    threads_angle: str = "problem_solution",
    threads_tone: str = "zalpa",
) -> dict[str, Any]:
    legacy = _resolve_legacy_product(tenant_id, int(os_product_id))
    row = create_workflow(
        int(legacy.id),
        target_platform=target_platform,
        destination_url=destination_url,
        cta_keyword=cta_keyword,
        threads_angle=threads_angle,
        threads_tone=threads_tone,
    )
    return {
        "ok": True,
        "os_product_id": int(os_product_id),
        "legacy_product_id": int(legacy.id),
        "workflow": workflow_to_dict(row),
    }


def plan_growth_workflow(workflow_id: int, *, force: bool = False) -> dict[str, Any]:
    return build_campaign_plan(int(workflow_id), force=bool(force))
