"""Conservative, resumable supplier discovery for unlinked dropship products.

Five existing supplier adapters are queried read-only. Only verifiable product
identity and matching variants are linked; similarity is never sufficient.
Shipping, stock, MOQ and provenance unknowns remain operator-review items.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.db import get_db
from app.os.models import OSBackgroundTask, OSProduct, OSProductVariant, OSSupplier, OSSupplierOffer
from app.os.schema import ensure_os_schema
from app.os.supplier_mapping_service import _candidate_evidence, link_supplier_candidate
from app.services.supplier_match_policy import evaluate, normalize
from app.suppliers.registry import get_adapter, supplier_codes

logger = logging.getLogger(__name__)
PROVIDERS = frozenset(supplier_codes())


def _json_dict(value: str) -> dict[str, Any]:
    try:
        obj = json.loads(value or "{}")
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError):
        return {}


def _detail_identity(master: OSProduct, variant: OSProductVariant | None, candidate: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    content = _json_dict(master.content_json)
    origin = content.get("supplier_origin")
    if not isinstance(origin, dict):
        origin = {}
    code = normalize(origin.get("supplier_code") or content.get("legacy_source"))
    source_id = normalize(origin.get("supplier_product_id") or content.get("legacy_source_id"))
    supplier = normalize(candidate.supplier_id)
    candidate_id = normalize(candidate.raw_id)
    same_origin = bool(code and source_id and code == supplier and source_id == candidate_id)

    # Source product IDs are scoped to the issuing supplier, never treated as
    # universal codes or cross-supplier identity proofs.
    provenance_key = f"{supplier}:{source_id}" if same_origin else ""
    raw = candidate.raw_data if isinstance(candidate.raw_data, dict) else {}
    candidate_model = str(raw.get("model") or raw.get("modelNumber") or "")
    master_model = str(content.get("model") or "")
    known_model = master_model and candidate_model

    variants = content.get("variants")
    has_extra_variants = isinstance(variants, list) and len(variants) > 1
    simple_variant = not variant or normalize(variant.option_key) in {"", "__default__", "default", "basic", "기본", "기본옵션"}
    simple_candidate = not bool(candidate.options)
    # Image reference equality is only a supporting signal, not identity proof.
    reference_images = content.get("images") if isinstance(content.get("images"), list) else []
    common_image = bool(set(str(x).strip() for x in reference_images if x) & set(str(x).strip() for x in (candidate.images or ()) if x))

    master_fields = {
        "name": master.name, "fulfillment_mode": master.fulfillment_mode,
        "manufacturer_code": provenance_key or str(content.get("manufacturer_code") or ""),
        "barcode": (variant.barcode if variant else "") or str(content.get("barcode") or ""),
        "option_key": "default" if simple_variant and not has_extra_variants else str(variant.option_key if variant else ""),
        "model": master_model if known_model else ("same-source-id" if same_origin else ""),
        "pack_size": "1" if same_origin and simple_variant and not has_extra_variants else str(content.get("pack_size") or ""),
        "unit": "ea" if same_origin and simple_variant else str(content.get("unit") or ""),
        "image_verified": common_image,
    }
    evidence = _candidate_evidence(candidate)
    candidate_fields = {
        "name": candidate.name, "fulfillment_mode": "dropship",
        "manufacturer_code": provenance_key or str(raw.get("manufacturer_code") or raw.get("manufacturerCode") or ""),
        "barcode": str(raw.get("barcode") or raw.get("ean") or raw.get("gtin") or ""),
        "option_key": "default" if simple_candidate else "",
        "model": candidate_model if known_model else ("same-source-id" if same_origin else ""),
        "pack_size": "1" if same_origin and simple_candidate else str(raw.get("pack_size") or ""),
        "unit": "ea" if same_origin and simple_candidate else str(raw.get("unit") or ""),
        "image_verified": common_image,
        "online_sale_allowed": raw.get("online_sale_allowed") is True,
        "variant_identity_verified": bool(evidence["variant_identity_verified"]) and simple_candidate,
        "supply_price_krw": candidate.supply_price if evidence["price_known"] else None,
        "shipping_fee_krw": evidence["shipping_fee_krw"] if evidence["shipping_fee_known"] else None,
        "stock_known": bool(evidence["stock_known"]),
        "stock_qty": evidence["stock_qty"],
        "moq": evidence["moq"] if evidence["moq_known"] else None,
    }
    return master_fields, candidate_fields


def _next_cursor(tenant_id: int) -> int:
    # Automatic cycles advance through all items rather than rescanning the first page.
    with get_db() as db:
        rows = (db.query(OSBackgroundTask)
                .filter_by(tenant_id=int(tenant_id), task_type="supplier_auto_match", status="succeeded")
                .order_by(OSBackgroundTask.id.desc()).limit(100).all())
        for row in rows:
            result = _json_dict(row.result_json)
            details = result.get("result") if isinstance(result.get("result"), dict) else result
            # A preview must not advance the cursor of subsequent real writes.
            if details.get("dry_run", True) is False:
                return int(details.get("next_cursor") or 0)
        return 0


def scan_unmapped_products(
    *, tenant_id: int = 1, limit: int = 10, start_after: int | None = None,
    dry_run: bool = True, selected_suppliers: list[str] | None = None,
    candidates_per_supplier: int = 5,
) -> dict[str, Any]:
    """Scan bounded pages; never auto-write marketplace listings or supplier orders."""
    ensure_os_schema()
    limit = max(1, min(int(limit), 25))
    providers = sorted(PROVIDERS.intersection(
        str(x).strip().lower() for x in (selected_suppliers or sorted(PROVIDERS))
    ))
    if not providers:
        raise ValueError("사용 가능한 공급처 코드가 없습니다.")
    cursor = _next_cursor(tenant_id) if start_after is None else max(0, int(start_after))
    with get_db() as db:
        already_linked = (
            db.query(OSSupplierOffer.product_id)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(OSSupplier.code.in_(sorted(PROVIDERS)),
                    OSSupplierOffer.status == "active")
            .distinct()
        )
        targets = (db.query(OSProduct)
            .filter(OSProduct.tenant_id == int(tenant_id),
                    OSProduct.fulfillment_mode == "dropship",
                    OSProduct.id > cursor,
                    ~OSProduct.id.in_(already_linked))
            .order_by(OSProduct.id.asc())
            .limit(limit)
            .all())
        snapshots = []
        for target in targets:
            variant_rows = (db.query(OSProductVariant)
                .filter_by(product_id=int(target.id))
                .order_by(OSProductVariant.id.asc()).limit(2).all())
            # Do not guess which option is bought when a product has multiple variants.
            snapshots.append((int(target.id), str(target.name), target, variant_rows))

    result: dict[str, Any] = {
        "ok": True, "tenant_id": int(tenant_id), "dry_run": bool(dry_run),
        "providers": providers, "start_after": cursor, "scanned": 0,
        "linked": 0, "review": 0, "no_candidate": 0, "failed": 0,
        "next_cursor": 0, "items": [],
        "marketplace_mutations_performed": 0, "supplier_mutations_performed": 0,
    }
    for pid, name, target, variant_rows in snapshots:
        item: dict[str, Any] = {"product_id": pid, "name": name, "status": "NO_CANDIDATE",
                                "candidates": 0, "reasons": [], "supplier_code": "",
                                "supplier_product_id": "", "landed_cost_krw": None}
        try:
            review_reasons: set[str] = set()
            eligible: list[tuple[int, str, str]] = []
            if len(variant_rows) > 1:
                item.update(status="REVIEW", reasons=["MULTIPLE_VARIANTS_REQUIRE_OPTION_VERIFICATION"])
            else:
                variant = variant_rows[0] if variant_rows else None
                for code in providers:
                    adapter = get_adapter(code)
                    if not adapter or not adapter.is_available():
                        review_reasons.add(f"{code}:UNCONFIGURED")
                        continue
                    try:
                        rows = adapter.search(name, limit=max(1, min(candidates_per_supplier, 10)),
                                              min_price=0, moq=999999)
                    except Exception as exc:
                        review_reasons.add(f"{code}:SEARCH_FAILED")
                        logger.warning("Supplier scan search failed product=%s supplier=%s: %s", pid, code, exc)
                        continue
                    for found in rows:
                        item["candidates"] += 1
                        try:
                            detail = adapter.get_product(str(found.raw_id))
                            if not detail:
                                review_reasons.add("DETAIL_UNAVAILABLE")
                                continue
                            master_fields, candidate_fields = _detail_identity(target, variant, detail)
                            decision = evaluate(master_fields, candidate_fields)
                            if decision.status == "EXACT" and decision.landed_cost_krw is not None:
                                eligible.append((decision.landed_cost_krw, code, str(detail.raw_id)))
                            elif decision.status == "REVIEW":
                                review_reasons.update(decision.reasons)
                        except Exception as exc:
                            review_reasons.add("CANDIDATE_DETAIL_FAILED")
                            logger.warning("Supplier detail failed product=%s supplier=%s: %s", pid, code, exc)
                if eligible:
                    landed, code, source_id = sorted(eligible)[0]
                    item.update(status="EXACT", supplier_code=code,
                                supplier_product_id=source_id, landed_cost_krw=landed)
                    if not dry_run:
                        # Defensive recheck. Unique offer keys are not globally reparented.
                        with get_db() as db:
                            owner = (db.query(OSSupplierOffer.product_id)
                                .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
                                .filter(OSSupplier.code == code,
                                        OSSupplierOffer.supplier_product_id == source_id)
                                .first())
                            already = (db.query(OSSupplierOffer.id)
                                .filter(OSSupplierOffer.product_id == pid).first())
                        if owner and int(owner[0]) != pid:
                            item.update(status="REVIEW", reasons=["SUPPLIER_ITEM_LINKED_TO_ANOTHER_PRODUCT"])
                        elif already:
                            item.update(status="REVIEW", reasons=["CONCURRENT_OR_EXISTING_LINK"])
                        else:
                            link_supplier_candidate(tenant_id=tenant_id, product_id=pid,
                                                    supplier_code=code, supplier_product_id=source_id)
                            item["status"] = "LINKED"
                            result["linked"] += 1
                elif item["candidates"] or review_reasons:
                    item.update(status="REVIEW", reasons=sorted(review_reasons)[:20])
        except Exception as exc:
            item.update(status="ERROR", reasons=[type(exc).__name__])
            result["failed"] += 1
            logger.exception("supplier auto match error product_id=%s", pid)
        if item["status"] == "REVIEW":
            result["review"] += 1
        if item["status"] == "NO_CANDIDATE":
            result["no_candidate"] += 1
        result["items"].append(item)
        result["scanned"] += 1
    result["next_cursor"] = snapshots[-1][0] if len(snapshots) == limit else 0
    result["ok"] = result["failed"] == 0
    return result
