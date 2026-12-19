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
from app.os.catalog_contracts import SupplierCatalogItem, SupplierCatalogVariant
from app.os.models import OSProduct
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.suppliers.base import NormalizedProduct
from app.suppliers.registry import get_adapter, supplier_codes


_ALLOWED_SUPPLIERS = frozenset(supplier_codes())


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


def _int_if_present(raw: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        if key not in raw:
            continue
        value = raw.get(key)
        if value is None or value == "":
            continue
        try:
            return int(float(value))
        except (TypeError, ValueError):
            continue
    return None


def _ownerclan_stock_evidence(raw: dict[str, Any]) -> tuple[int | None, bool]:
    options = raw.get("options")
    if not isinstance(options, list) or not options:
        return None, False
    quantities: list[int] = []
    for option in options:
        if not isinstance(option, dict) or "quantity" not in option:
            return None, False
        try:
            quantities.append(max(0, int(option.get("quantity"))))
        except (TypeError, ValueError):
            return None, False
    return sum(quantities), True


def _candidate_evidence(product: NormalizedProduct) -> dict[str, Any]:
    raw = product.raw_data if isinstance(product.raw_data, dict) else {}
    supplier = str(product.supplier_id or "").lower()

    price_known = float(product.supply_price or 0) > 0
    stock_value: int | None = None
    stock_known = False
    shipping_value: int | None = None
    shipping_known = False
    moq_value: int | None = None
    moq_known = False
    variant_identity_verified = not bool(product.options)

    if supplier == "ownerclan":
        stock_value, stock_known = _ownerclan_stock_evidence(raw)
        shipping_value = _int_if_present(
            raw,
            "shippingFee",
            "shipping_fee",
            "deliveryFee",
            "delivery_fee",
        )
        shipping_known = shipping_value is not None
        moq_value = _int_if_present(raw, "moq", "minimumQty", "minOrderQty")
        moq_known = moq_value is not None
        # Current OwnerClan item query exposes attributes but no stable option key.
        variant_identity_verified = not bool(product.options)

    elif supplier == "onchannel" and "prd_code" in raw:
        options = raw.get("options") or []
        status = _int_if_present(raw, "prd_state")
        if status in {2, 3, 4, 5}:
            stock_value = 0
        elif options and all(_int_if_present(option, "option_sec") in {1, 2, 3} for option in options):
            active = [option for option in options if _int_if_present(option, "option_sec") == 1]
            if all(_int_if_present(option, "amount") is not None for option in active):
                stock_value = sum(max(0, _int_if_present(option, "amount")) for option in active)
        stock_known = stock_value is not None
        shipping_value = _int_if_present(raw.get("extends_info") or {}, "send_price")
        shipping_known = shipping_value is not None

    elif supplier == "domesin":
        status = _int_if_present(raw, "status")
        if status in {1, 2, 3}:
            stock_value = 0
        elif _int_if_present(raw, "i_hold_free") != 1:
            stock_value = _int_if_present(raw, "i_hold")
        stock_known = stock_value is not None and stock_value >= 0
        delivery_type = _int_if_present(raw, "delivery_type")
        shipping_value = 0 if delivery_type == 1 else (
            _int_if_present(raw, "delivery_amount") if delivery_type == 0 else None
        )
        shipping_known = shipping_value is not None

    elif supplier in {"domeggook", "domemai"}:
        market = "dome" if supplier == "domeggook" else "supply"
        qty = raw.get("qty") or {}
        deli = raw.get("deli") or {}
        stock_value = _int_if_present(qty, "inventory")
        stock_known = stock_value is not None and stock_value >= 0
        moq_value = _int_if_present(qty, f"{market}Moq")
        moq_known = moq_value is not None and moq_value > 0
        shipping_value = _int_if_present(deli.get(market) or {}, "fee")
        shipping_known = shipping_value is not None
        # The shared detail response may expose options separately.
        variant_identity_verified = False

    return {
        "price_known": price_known,
        "stock_known": stock_known,
        "stock_qty": stock_value,
        "shipping_fee_known": shipping_known,
        "shipping_fee_krw": shipping_value,
        "moq_known": moq_known,
        "moq": moq_value,
        "variant_identity_verified": variant_identity_verified,
    }


def _candidate(product: NormalizedProduct, target: OSProduct) -> dict[str, Any]:
    evidence = _candidate_evidence(product)
    return {
        "supplier_code": str(product.supplier_id or ""),
        "supplier_product_id": str(product.raw_id or ""),
        "name": str(product.name or ""),
        "source_url": str(product.raw_url or ""),
        "supply_price_krw": int(round(float(product.supply_price or 0))),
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
    suppliers = [selected_supplier] if selected_supplier else list(supplier_codes())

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


def _catalog_item_from_candidate(product: NormalizedProduct) -> SupplierCatalogItem:
    evidence = _candidate_evidence(product)
    variants: tuple[SupplierCatalogVariant, ...] = ()

    # If the supplier product has option groups but no stable supplier-variant
    # identifier in the current adapter, create an explicit unverified variant.
    # This intentionally keeps variant_identity_verified=False.
    if not evidence["variant_identity_verified"]:
        variants = (
            SupplierCatalogVariant(
                supplier_variant_id="",
                option_key="__unverified__",
                option_values={},
                supply_price_krw=(
                    int(round(float(product.supply_price)))
                    if evidence["price_known"]
                    else None
                ),
                stock_qty=(
                    int(evidence["stock_qty"])
                    if evidence["stock_known"] and evidence["stock_qty"] is not None
                    else None
                ),
                status="active",
                raw={"option_groups": product.options},
            ),
        )

    return SupplierCatalogItem(
        supplier_code=str(product.supplier_id or ""),
        supplier_product_id=str(product.raw_id or ""),
        name=str(product.name or ""),
        source_url=str(product.raw_url or ""),
        brand=str(product.brand or ""),
        category=str(product.category or ""),
        origin=str(product.origin or ""),
        material=str(product.material or ""),
        images=tuple(product.images or ()),
        detail_images=tuple(product.detail_images or ()),
        supply_price_krw=(
            int(round(float(product.supply_price)))
            if evidence["price_known"]
            else None
        ),
        stock_qty=(
            int(evidence["stock_qty"])
            if evidence["stock_known"] and evidence["stock_qty"] is not None
            else None
        ),
        shipping_fee_krw=(
            int(evidence["shipping_fee_krw"])
            if evidence["shipping_fee_known"] and evidence["shipping_fee_krw"] is not None
            else None
        ),
        moq=(
            int(evidence["moq"])
            if evidence["moq_known"] and evidence["moq"] is not None
            else None
        ),
        lead_time_days=None,
        online_sale_allowed=None,
        authenticity_evidence_available=None,
        verification_source=f"{product.supplier_id}:live-detail",
        verification_note=(
            "Operator-selected supplier mapping. Only raw-response-backed commercial "
            "facts are marked verified; adapter defaults remain unknown."
        ),
        variants=variants,
        raw=product.raw_data if isinstance(product.raw_data, dict) else {},
    )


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

    # Global supplier item identity is unique, independent of seller/tenant.
    # Do not silently reassign an existing offer to another canonical product.
    from app.os.models import OSSupplier, OSSupplierOffer
    with get_db() as db:
        owner = (
            db.query(OSSupplierOffer.product_id)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(OSSupplier.code == code, OSSupplierOffer.supplier_product_id == raw_id)
            .first()
        )
        if owner and int(owner[0]) != int(target.id):
            raise ValueError("동일 공급처 상품이 다른 통합 상품에 연결되어 있습니다. 수동 검토가 필요합니다.")

    normalized = adapter.get_product(raw_id)
    if not normalized:
        raise LookupError("공급처 상품 상세를 조회하지 못했습니다.")

    catalog_item = _catalog_item_from_candidate(normalized)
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
