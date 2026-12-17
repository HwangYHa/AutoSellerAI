"""Next.js-facing SEO diagnostic facade.

The legacy SEO engine is keyed by app.db.Product while Commerce OS v4 is keyed
by OSProduct.  This facade keeps that bridge explicit by resolving products by
SKU and exposes read-only/latest audit data to the Commerce Console.
"""
from __future__ import annotations

from typing import Any, Iterable

from app.db import Product, get_db
from app.os.models import OSProduct
from app.seo.market_optimizer import MarketSeoOptimizer


def _os_to_legacy_ids(tenant_id: int, os_product_ids: Iterable[int]) -> dict[int, int]:
    ids = {int(x) for x in os_product_ids if int(x) > 0}
    if not ids:
        return {}
    with get_db() as db:
        os_rows = (
            db.query(OSProduct)
            .filter(OSProduct.tenant_id == int(tenant_id), OSProduct.id.in_(ids))
            .all()
        )
        skus = {str(row.sku or "").strip() for row in os_rows if str(row.sku or "").strip()}
        legacy_rows = db.query(Product).filter(Product.sku.in_(skus)).all() if skus else []
        by_sku = {str(row.sku or "").strip(): int(row.id) for row in legacy_rows}
        return {
            int(row.id): by_sku[str(row.sku or "").strip()]
            for row in os_rows
            if str(row.sku or "").strip() in by_sku
        }


def _legacy_to_os(tenant_id: int, legacy_product_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    ids = {int(x) for x in legacy_product_ids if int(x) > 0}
    if not ids:
        return {}
    with get_db() as db:
        legacy_rows = db.query(Product).filter(Product.id.in_(ids)).all()
        by_id = {int(row.id): row for row in legacy_rows}
        skus = {str(row.sku or "").strip() for row in legacy_rows if str(row.sku or "").strip()}
        os_rows = (
            db.query(OSProduct)
            .filter(OSProduct.tenant_id == int(tenant_id), OSProduct.sku.in_(skus))
            .all()
            if skus
            else []
        )
        os_by_sku = {str(row.sku or "").strip(): row for row in os_rows}
        out: dict[int, dict[str, Any]] = {}
        for legacy_id, legacy in by_id.items():
            os_row = os_by_sku.get(str(legacy.sku or "").strip())
            out[legacy_id] = {
                "legacy_product_id": legacy_id,
                "os_product_id": int(os_row.id) if os_row else None,
                "sku": str(legacy.sku or ""),
                "name": str(legacy.name or ""),
            }
        return out


def seo_board(
    tenant_id: int,
    *,
    platform: str = "",
    os_product_id: int | None = None,
    limit: int = 300,
) -> dict[str, Any]:
    audits = MarketSeoOptimizer.latest_audits(platform=platform, limit=max(1, min(int(limit), 2000)))
    legacy_ids = [int(row.get("product_id") or 0) for row in audits]
    links = _legacy_to_os(tenant_id, legacy_ids)
    if os_product_id:
        wanted = _os_to_legacy_ids(tenant_id, [os_product_id])
        legacy_id = wanted.get(int(os_product_id))
        audits = [row for row in audits if legacy_id and int(row.get("product_id") or 0) == legacy_id]

    rows: list[dict[str, Any]] = []
    for row in audits:
        legacy_id = int(row.get("product_id") or 0)
        link = links.get(legacy_id, {})
        rows.append({
            **row,
            "legacy_product_id": legacy_id,
            "os_product_id": link.get("os_product_id"),
            "sku": link.get("sku", ""),
            "os_product_name": link.get("name", ""),
        })

    return {
        "ok": True,
        "capabilities": MarketSeoOptimizer.capabilities(),
        "metrics": {
            "audits": len(rows),
            "critical": sum(1 for row in rows if int(row.get("critical_count") or 0) > 0),
            "sales_protected": sum(1 for row in rows if bool(row.get("sales_protected"))),
            "grade_s": sum(1 for row in rows if str(row.get("priority_grade") or "") == "S"),
            "grade_a": sum(1 for row in rows if str(row.get("priority_grade") or "") == "A"),
        },
        "items": rows,
        "marketplace_mutations_performed": 0,
    }


def run_seo_audit(
    tenant_id: int,
    *,
    os_product_ids: Iterable[int] | None,
    platforms: Iterable[str],
    deep: bool = True,
) -> dict[str, Any]:
    platform_list = [x for x in platforms if x in {"coupang", "smartstore"}]
    if not platform_list:
        raise ValueError("진단할 판매채널이 필요합니다.")

    legacy_ids: list[int] | None = None
    mapping: dict[int, int] = {}
    if os_product_ids:
        mapping = _os_to_legacy_ids(tenant_id, os_product_ids)
        legacy_ids = list(mapping.values())
        if not legacy_ids:
            raise ValueError("선택한 Commerce OS 상품과 연결된 기존 상품 레코드를 찾을 수 없습니다.")

    optimizer = MarketSeoOptimizer()
    results = optimizer.audit_selected(
        platforms=platform_list,
        product_ids=legacy_ids,
        deep=bool(deep),
    )
    reverse = {legacy_id: os_id for os_id, legacy_id in mapping.items()}
    for row in results:
        row["legacy_product_id"] = int(row.get("product_id") or 0)
        row["os_product_id"] = reverse.get(int(row.get("product_id") or 0))
    return {
        "ok": True,
        "count": len(results),
        "items": results,
        "marketplace_mutations_performed": 0,
    }
