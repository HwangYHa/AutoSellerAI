"""Supplier candidate search and explicit product mapping.

This service never guesses a supplier mapping. Search is read-only. A mapping is
written only after an operator explicitly selects a supplier candidate.

Commercial facts are promoted to OSOfferVerification only when the supplier's raw
response actually proves them. Adapter compatibility defaults are not treated as
verified evidence.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from app.db import get_db
from app.os.catalog import ingest_supplier_catalog_item
from app.os.models import OSProduct
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.suppliers.base import NormalizedProduct
from app.os.supplier_evidence import candidate_evidence, catalog_item_from_candidate
from app.suppliers.registry import get_adapter


_ALLOWED_SUPPLIERS = {"onchannel", "ownerclan"}

# Backward-compatible internal aliases. The implementation now lives in the
# shared supplier_evidence trust boundary.
_candidate_evidence = candidate_evidence
_catalog_item_from_candidate = catalog_item_from_candidate


def _clean_text(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣]+", "", str(value or "").lower())


def _similarity(left: str, right: str) -> float:
    a = _clean_text(left)
    b = _clean_text(right)
    if not a or not b:
        return 0.0
    return round(SequenceMatcher(None, a, b).ratio(), 4)


def _product(tenant_id: int, product_id: int) -> OSProduct:
    with get_db() as db:
        row = (
            db.query(OSProduct)
            .filter(
                OSProduct.id == int(product_id),
                OSProduct.tenant_id == int(tenant_id),
            )
            .first()
        )
        if not row:
            raise LookupError("상품을 찾을 수 없습니다.")
        db.expunge(row)
        return row


def _candidate(product: NormalizedProduct, target: OSProduct) -> dict[str, Any]:
    evidence = candidate_evidence(product)
    return {
        "supplier_code": str(product.supplier_id or ""),
        "supplier_product_id": str(product.raw_id or ""),
        "name": str(product.name or ""),
        "source_url": str(product.raw_url or ""),
        "supply_price_krw": evidence["supply_price_krw"],
        "stock_qty": evidence["stock_qty"],
        "shipping_fee_krw": evidence["shipping_fee_krw"],
        "moq": evidence["moq"],
        "category": str(product.category or ""),
        "brand": str(product.brand or ""),
        "origin": str(product.origin or ""),
        "image_url": str((product.images or [""])[0] or ""),
        "option_groups": len(product.options or []),
        "similarity": _similarity(target.name, product.name),
        "evidence": evidence,
        "ready_after_link": all((
            evidence["price_known"],
            evidence["shipping_fee_known"],
            evidence["stock_known"],
            evidence["moq_known"],
            evidence["variant_identity_verified"],
            evidence["online_sale_allowed_known"],
            evidence["online_sale_allowed"] is True,
            # Current supplier APIs do not prove authenticity. Manual evidence
            # is therefore required before automatic dropship ordering.
            False,
        )),
    }


def search_supplier_candidates(
    *,
    tenant_id: int,
    product_id: int,
    keyword: str,
    supplier_code: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    ensure_os_schema()
    target = _product(tenant_id, product_id)
    token = str(keyword or "").strip() or str(target.name or "").strip()
    selected_supplier = str(supplier_code or "").strip().lower()
    suppliers = [selected_supplier] if selected_supplier else ["onchannel", "ownerclan"]

    results: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []

    for code in suppliers:
        if code not in _ALLOWED_SUPPLIERS:
            continue
        adapter = get_adapter(code)
        available = bool(adapter and adapter.is_available())
        source_meta = {
            "supplier_code": code,
            "available": available,
            "count": 0,
            "error": "",
        }
        if not available:
            sources.append(source_meta)
            continue

        try:
            found = adapter.search(
                token,
                limit=max(1, min(int(limit), 50)),
                min_price=0,
                moq=999999,
            )
            candidates = [_candidate(row, target) for row in found]
            source_meta["count"] = len(candidates)
            results.extend(candidates)
        except Exception as exc:
            source_meta["error"] = f"{type(exc).__name__}: {exc}"[:400]
        sources.append(source_meta)

    results.sort(
        key=lambda row: (
            -float(row["similarity"]),
            int(row["supply_price_krw"] or 0) if int(row["supply_price_krw"] or 0) > 0 else 10**12,
            row["supplier_code"],
        )
    )

    return {
        "ok": True,
        "product": {
            "id": int(target.id),
            "sku": str(target.sku or ""),
            "name": str(target.name or ""),
            "brand": str(target.brand or ""),
            "category": str(target.category or ""),
        },
        "keyword": token,
        "supplier_code": selected_supplier,
        "sources": sources,
        "items": results[: max(1, min(int(limit), 50))],
        "count": min(len(results), max(1, min(int(limit), 50))),
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }


def link_supplier_candidate(
    *,
    tenant_id: int,
    product_id: int,
    supplier_code: str,
    supplier_product_id: str,
) -> dict[str, Any]:
    ensure_os_schema()
    target = _product(tenant_id, product_id)
    code = str(supplier_code or "").strip().lower()
    raw_id = str(supplier_product_id or "").strip()

    if code not in _ALLOWED_SUPPLIERS:
        raise ValueError("지원하지 않는 공급처입니다.")
    if not raw_id:
        raise ValueError("공급처 상품코드가 필요합니다.")

    adapter = get_adapter(code)
    if not adapter or not adapter.is_available():
        raise ValueError(f"{code} 공급처 연결 설정이 준비되지 않았습니다.")

    normalized = adapter.get_product(raw_id)
    if not normalized:
        raise LookupError("공급처 상품 상세를 조회하지 못했습니다.")

    catalog_item = catalog_item_from_candidate(normalized)
    result = ingest_supplier_catalog_item(
        catalog_item,
        product_id=int(target.id),
        update_product_fields=False,
    )
    if not result.get("ok"):
        raise ValueError(str(result.get("error") or "공급상품 연결에 실패했습니다."))

    verification_ids = [int(value) for value in result.get("verification_ids") or []]
    ready = False
    verification: dict[str, Any] = {}
    if verification_ids:
        with get_db() as db:
            row = db.get(OSOfferVerification, verification_ids[0])
            if row:
                ready = bool(row.dropship_order_ready())
                verification = {
                    "price_known": bool(row.price_known),
                    "shipping_fee_known": bool(row.shipping_fee_known),
                    "stock_known": bool(row.stock_known),
                    "moq_known": bool(row.moq_known),
                    "variant_identity_verified": bool(row.variant_identity_verified),
                    "online_sale_allowed": bool(row.online_sale_allowed),
                    "authenticity_evidence_available": bool(row.authenticity_evidence_available),
                }

    return {
        "ok": True,
        "product_id": int(target.id),
        "supplier_code": code,
        "supplier_product_id": raw_id,
        "offer_ids": [int(value) for value in result.get("offer_ids") or []],
        "verification_ids": verification_ids,
        "dropship_order_ready": ready,
        "verification": verification,
        "data_quality_errors": result.get("data_quality_errors") or [],
        "compliance_unknowns": result.get("compliance_unknowns") or [],
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }
