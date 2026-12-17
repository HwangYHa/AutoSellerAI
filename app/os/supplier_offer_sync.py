"""Periodic refresh of already-mapped supplier offers.

Only facts proven by the current supplier response are updated. Compatibility
defaults from legacy adapters never become canonical truth.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.models import OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_evidence import (
    SUPPORTED_LIVE_SUPPLIERS,
    commercial_evidence_for_offer,
)
from app.suppliers.registry import get_adapter


def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, sort_keys=True, default=str)


def _recompute_status(row: OSOfferVerification) -> str:
    if all((
        row.price_known,
        row.shipping_fee_known,
        row.stock_known,
        row.moq_known,
        row.variant_identity_verified,
        row.online_sale_allowed_known,
        row.online_sale_allowed,
        row.authenticity_evidence_known,
        row.authenticity_evidence_available,
    )):
        return "verified"
    if any((
        row.price_known,
        row.shipping_fee_known,
        row.stock_known,
        row.moq_known,
        row.variant_identity_verified,
        row.online_sale_allowed,
        row.authenticity_evidence_available,
    )):
        return "needs_review"
    return "unverified"


def refresh_supplier_offers(
    *,
    tenant_id: int = 1,
    supplier_codes: list[str] | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """Refresh existing mapped offers without inventing missing commercial facts."""
    ensure_os_schema()
    selected = {
        str(code or "").strip().lower()
        for code in (supplier_codes or list(SUPPORTED_LIVE_SUPPLIERS))
        if str(code or "").strip()
    }
    selected &= set(SUPPORTED_LIVE_SUPPLIERS)
    max_rows = max(1, min(int(limit), 5000))

    with get_db() as db:
        rows = (
            db.query(
                OSSupplierOffer.id,
                OSSupplier.code,
                OSSupplierOffer.supplier_product_id,
            )
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
            .filter(
                OSProduct.tenant_id == int(tenant_id),
                OSSupplierOffer.status == "active",
                OSSupplier.code.in_(sorted(selected)),
            )
            .order_by(
                OSSupplierOffer.last_synced_at.asc().nullsfirst(),
                OSSupplierOffer.id.asc(),
            )
            .limit(max_rows)
            .all()
        )

    stats: dict[str, Any] = {
        "ok": True,
        "tenant_id": int(tenant_id),
        "selected_suppliers": sorted(selected),
        "scanned": len(rows),
        "remote_products": 0,
        "offers_updated": 0,
        "facts_updated": 0,
        "variant_blocked": 0,
        "unavailable": 0,
        "errors": 0,
        "details": [],
    }

    product_cache: dict[tuple[str, str], Any] = {}

    # OwnerClan officially supports itemsByKeys batch lookup. Preload mapped
    # products once per cycle to avoid one HTTP request per offer.
    owner_keys = list(dict.fromkeys(
        str(product_key or "").strip()
        for _, supplier_code, product_key in rows
        if str(supplier_code or "").strip().lower() == "ownerclan"
        and str(product_key or "").strip()
    ))
    if owner_keys:
        adapter = get_adapter("ownerclan")
        if adapter and adapter.is_available() and hasattr(adapter, "get_products_by_ids"):
            bulk = adapter.get_products_by_ids(owner_keys)
            if isinstance(bulk, dict):
                for key, product in bulk.items():
                    product_cache[("ownerclan", str(key))] = product
                stats["remote_products"] += len(bulk)

    for offer_id, supplier_code, row_product_key in rows:
        try:
            with get_db() as db:
                offer = db.get(OSSupplierOffer, int(offer_id))
                supplier = db.get(OSSupplier, int(offer.supplier_id)) if offer else None
                if offer is None or supplier is None:
                    continue
                code = str(supplier.code or supplier_code or "").strip().lower()
                product_key = str(offer.supplier_product_id or row_product_key or "").strip()
                supplier_variant_id = str(offer.supplier_variant_id or "").strip()
                variant_specific = bool(
                    supplier_variant_id
                    and supplier_variant_id != "__default__"
                )
                old = {
                    "supply_price_krw": offer.supply_price_krw,
                    "shipping_fee_krw": offer.shipping_fee_krw,
                    "stock_qty": offer.stock_qty,
                    "moq": offer.moq,
                }

            adapter = get_adapter(code)
            if not adapter or not adapter.is_available():
                stats["unavailable"] += 1
                stats["details"].append({
                    "offer_id": int(offer_id),
                    "supplier": code,
                    "status": "adapter_unavailable",
                })
                continue

            cache_key = (code, product_key)
            if cache_key not in product_cache:
                product_cache[cache_key] = adapter.get_product(product_key)
                stats["remote_products"] += 1
            normalized = product_cache[cache_key]
            if normalized is None:
                stats["errors"] += 1
                stats["details"].append({
                    "offer_id": int(offer_id),
                    "supplier": code,
                    "status": "remote_product_missing",
                })
                continue

            evidence = commercial_evidence_for_offer(
                normalized,
                supplier_variant_id=supplier_variant_id,
            )
            raw_product = (
                normalized.raw_data
                if isinstance(normalized.raw_data, dict)
                else {}
            )
            raw_options = raw_product.get("options")
            has_unstable_options = (
                isinstance(raw_options, list)
                and bool(raw_options)
                and not bool(evidence["variant_identity_verified"])
            )

            with get_db() as db:
                offer = db.get(OSSupplierOffer, int(offer_id))
                if offer is None:
                    continue
                verification = db.query(OSOfferVerification).filter_by(
                    offer_id=int(offer.id)
                ).first()
                if verification is None:
                    verification = OSOfferVerification(offer_id=int(offer.id))
                    db.add(verification)
                    db.flush()

                changed_fields: list[str] = []
                if has_unstable_options:
                    # No current adapter provides a stable option identifier for
                    # these option groups, so automatic ordering must remain gated.
                    verification.variant_identity_verified = False
                if variant_specific and not bool(evidence.get("variant_match_found")):
                    verification.variant_identity_verified = False
                    verification.verification_status = "needs_review"
                    verification.verification_source = f"{code}:auto-refresh"
                    verification.note = (
                        "Supplier variant key was not present in the current live "
                        "response; variant-specific price/stock were not mutated."
                    )
                    offer.last_synced_at = datetime.utcnow()
                    offer.raw_json = _json(normalized.raw_data)
                    db.commit()
                    stats["variant_blocked"] += 1
                    stats["details"].append({
                        "offer_id": int(offer.id),
                        "supplier": code,
                        "status": "variant_key_missing",
                    })
                    continue

                if has_unstable_options and variant_specific:
                    verification.verification_status = "needs_review"
                    verification.verification_source = f"{code}:auto-refresh"
                    verification.note = (
                        "Automatic refresh observed option groups without a stable "
                        "supplier variant identifier; variant-specific facts were not mutated."
                    )
                    offer.last_synced_at = datetime.utcnow()
                    offer.raw_json = _json(normalized.raw_data)
                    db.commit()
                    stats["variant_blocked"] += 1
                    stats["details"].append({
                        "offer_id": int(offer.id),
                        "supplier": code,
                        "status": "variant_identity_unavailable",
                    })
                    continue

                if evidence["price_known"] and evidence["supply_price_krw"] is not None:
                    value = int(evidence["supply_price_krw"])
                    if offer.supply_price_krw != value:
                        changed_fields.append("supply_price_krw")
                    offer.supply_price_krw = value
                    verification.price_known = True

                if evidence["shipping_fee_known"] and evidence["shipping_fee_krw"] is not None:
                    value = int(evidence["shipping_fee_krw"])
                    if offer.shipping_fee_krw != value:
                        changed_fields.append("shipping_fee_krw")
                    offer.shipping_fee_krw = value
                    verification.shipping_fee_known = True

                if evidence["stock_known"] and evidence["stock_qty"] is not None:
                    value = int(evidence["stock_qty"])
                    if offer.stock_qty != value:
                        changed_fields.append("stock_qty")
                    offer.stock_qty = value
                    verification.stock_known = True

                if evidence["moq_known"] and evidence["moq"] is not None:
                    value = int(evidence["moq"])
                    if offer.moq != value:
                        changed_fields.append("moq")
                    offer.moq = value
                    verification.moq_known = True

                if evidence["variant_identity_verified"]:
                    verification.variant_identity_verified = True

                if evidence.get("online_sale_allowed_known"):
                    verification.online_sale_allowed_known = True
                    verification.online_sale_allowed = bool(
                        evidence.get("online_sale_allowed")
                    )

                verification.verification_status = _recompute_status(verification)
                verification.verification_source = f"{code}:auto-refresh"
                verification.note = (
                    "Periodic supplier refresh. Only facts proven by the current "
                    "raw response were updated; missing fields preserved prior truth."
                )
                verification.verified_at = (
                    datetime.utcnow()
                    if verification.verification_status == "verified"
                    else None
                )

                offer.source_url = str(normalized.raw_url or offer.source_url or "")
                offer.raw_json = _json(normalized.raw_data)
                offer.last_synced_at = datetime.utcnow()
                db.commit()

                stats["offers_updated"] += 1
                stats["facts_updated"] += len(changed_fields)
                stats["details"].append({
                    "offer_id": int(offer.id),
                    "supplier": code,
                    "status": verification.verification_status,
                    "changed_fields": changed_fields,
                    "before": old,
                    "after": {
                        "supply_price_krw": offer.supply_price_krw,
                        "shipping_fee_krw": offer.shipping_fee_krw,
                        "stock_qty": offer.stock_qty,
                        "moq": offer.moq,
                    },
                })
        except Exception as exc:
            stats["errors"] += 1
            stats["details"].append({
                "offer_id": int(offer_id),
                "supplier": str(supplier_code or ""),
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}"[:500],
            })

    stats["ok"] = stats["errors"] == 0
    return stats
