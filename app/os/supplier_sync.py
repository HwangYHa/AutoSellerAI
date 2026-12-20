"""Safe live refresh for already-linked supplier offers.

Remote supplier detail is read-only. Commercial facts are refreshed from raw
supplier evidence while operator-reviewed compliance facts are preserved.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.catalog import ingest_supplier_catalog_item
from app.os.models import OSAuditEvent, OSBackgroundTask, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_mapping_service import _catalog_item_from_candidate
from app.suppliers.registry import get_adapter, supplier_codes as registered_supplier_codes


_SUPPORTED = frozenset(registered_supplier_codes())


def _snapshot_compliance(db, *, supplier_id: int, supplier_product_id: str) -> dict[str, dict[str, Any]]:
    rows = (
        db.query(OSSupplierOffer, OSOfferVerification)
        .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
        .filter(
            OSSupplierOffer.supplier_id == int(supplier_id),
            OSSupplierOffer.supplier_product_id == str(supplier_product_id),
        )
        .all()
    )
    result: dict[str, dict[str, Any]] = {}
    for offer, verification in rows:
        if verification is None:
            continue
        result[str(offer.supplier_variant_id or "__default__")] = {
            "online_sale_allowed": bool(verification.online_sale_allowed),
            "authenticity_evidence_available": bool(verification.authenticity_evidence_available),
            "note": str(verification.note or ""),
        }
    return result


def _restore_compliance(
    *,
    supplier_id: int,
    supplier_product_id: str,
    snapshot: dict[str, dict[str, Any]],
) -> None:
    if not snapshot:
        return
    with get_db() as db:
        rows = (
            db.query(OSSupplierOffer, OSOfferVerification)
            .join(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .filter(
                OSSupplierOffer.supplier_id == int(supplier_id),
                OSSupplierOffer.supplier_product_id == str(supplier_product_id),
            )
            .all()
        )
        for offer, verification in rows:
            old = snapshot.get(str(offer.supplier_variant_id or "__default__"))
            if not old:
                continue
            verification.online_sale_allowed = bool(old["online_sale_allowed"])
            verification.authenticity_evidence_available = bool(old["authenticity_evidence_available"])
            if old.get("note"):
                verification.note = str(old["note"])
            verification.verification_status = (
                "verified"
                if all((
                    verification.price_known,
                    verification.shipping_fee_known,
                    verification.stock_known,
                    verification.moq_known,
                    verification.variant_identity_verified,
                    verification.online_sale_allowed,
                    verification.authenticity_evidence_available,
                ))
                else "needs_review"
            )
        db.commit()


def _offer_facts(offer: OSSupplierOffer) -> dict[str, int | str | None]:
    return {
        "supply_price_krw": offer.supply_price_krw,
        "shipping_fee_krw": offer.shipping_fee_krw,
        "stock_qty": offer.stock_qty,
        "moq": offer.moq,
        "lead_time_days": offer.lead_time_days,
        "status": offer.status,
    }


def _record_supplier_changes(
    *, tenant_id: int, supplier_id: int, product_id: int, source_id: str,
    previous: dict[str, dict[str, Any]],
) -> int:
    """Append-only audit for changed/new/removed options; does not change offers."""
    count = 0
    with get_db() as db:
        rows = db.query(OSSupplierOffer).filter(
            OSSupplierOffer.supplier_id == int(supplier_id),
            OSSupplierOffer.product_id == int(product_id),
            OSSupplierOffer.supplier_product_id == str(source_id),
        ).all()
        remaining = dict(previous)
        for row in rows:
            option_key = str(row.supplier_variant_id or "__default__")
            old = remaining.pop(option_key, None)
            before = old.get("facts", {}) if old else {}
            after = _offer_facts(row)
            if before == after:
                continue
            db.add(OSAuditEvent(
                tenant_id=int(tenant_id), actor="supplier-sync",
                action="supplier.offer.facts.changed",
                entity_type="supplier_offer", entity_id=str(row.id),
                data_json=json.dumps({
                    "supplier_id": int(supplier_id),
                    "product_id": int(product_id),
                    "supplier_product_id": str(source_id),
                    "supplier_variant_id": str(row.supplier_variant_id or ""),
                    "change_type": "created" if not old else "updated",
                    "before": before, "after": after,
                }, ensure_ascii=False),
            ))
            count += 1
        for option_key, old in remaining.items():
            db.add(OSAuditEvent(
                tenant_id=int(tenant_id), actor="supplier-sync",
                action="supplier.offer.facts.changed",
                entity_type="supplier_offer", entity_id=str(old["offer_id"]),
                data_json=json.dumps({
                    "supplier_id": int(supplier_id),
                    "product_id": int(product_id),
                    "supplier_product_id": str(source_id),
                    "supplier_variant_id": option_key,
                    "change_type": "removed",
                    "before": old["facts"], "after": {},
                }, ensure_ascii=False),
            ))
            count += 1
        db.commit()
    return count

def cursor_from_supplier_runs(rows: list[Any]) -> int:
    """Only automatic refresh runs can advance the periodic processing cursor."""
    for row in rows:
        try:
            result = json.loads(row.result_json or "{}")
            data = result.get("supplier_sync", {})
            if isinstance(data, dict) and data.get("source") == "auto":
                return max(0, int(data.get("next_cursor") or 0))
        except (TypeError, ValueError, AttributeError):
            continue
    return 0


def _next_supplier_refresh_cursor(tenant_id: int) -> int:
    with get_db() as db:
        rows = (
            db.query(OSBackgroundTask)
            .filter_by(tenant_id=int(tenant_id), task_type="supplier_offer_sync", status="succeeded")
            .order_by(OSBackgroundTask.id.desc())
            .limit(100)
            .all()
        )
    return cursor_from_supplier_runs(rows)


def sync_linked_supplier_offers(
    *,
    tenant_id: int = 1,
    supplier_codes: list[str] | tuple[str, ...] | None = None,
    limit: int = 500,
    source: str = "manual",
    start_after: int | None = None,
) -> dict[str, Any]:
    """Refresh canonical offers. Automatic cycles advance by stable offer IDs."""
    ensure_os_schema()
    requested = {
        str(code or "").strip().lower()
        for code in (supplier_codes or tuple(sorted(_SUPPORTED)))
        if str(code or "").strip().lower() in _SUPPORTED
    }
    if not requested:
        requested = set(_SUPPORTED)

    is_auto = str(source).lower() == "auto"
    cursor = _next_supplier_refresh_cursor(tenant_id) if is_auto and start_after is None else max(0, int(start_after or 0))
    # Distinct source products are processed in stable offer-ID order, preventing
    # the first N supplier products from monopolizing every scheduled cycle.
    with get_db() as db:
        cursor_expr = func.min(OSSupplierOffer.id)
        rows = (
            db.query(
                OSSupplier.id,
                OSSupplier.code,
                OSSupplierOffer.product_id,
                OSSupplierOffer.supplier_product_id,
                cursor_expr.label("cursor_id"),
            )
            .join(OSSupplierOffer, OSSupplierOffer.supplier_id == OSSupplier.id)
            .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
            .filter(
                OSProduct.tenant_id == int(tenant_id),
                OSProduct.fulfillment_mode == "dropship",
                OSSupplier.code.in_(sorted(requested)),
                OSSupplierOffer.status == "active",
                OSSupplierOffer.id > cursor,
            )
            .group_by(
                OSSupplier.id, OSSupplier.code,
                OSSupplierOffer.product_id, OSSupplierOffer.supplier_product_id,
            )
            .order_by(cursor_expr.asc())
            .limit(max(1, min(int(limit), 5000)))
            .all()
        )
    # An empty tail advances the next scheduled cycle back to zero. When a
    # partial tail is encountered we have reached the end of this scan.
    next_cursor = int(rows[-1][4]) if len(rows) == max(1, min(int(limit), 5000)) else 0

    stats = {
        "targets": len(rows),
        "synced": 0,
        "unavailable": 0,
        "missing_remote": 0,
        "failed": 0,
        "offers_updated": 0,
        "facts_changed": 0,
    }
    errors: list[dict[str, str]] = []

    for supplier_id, supplier_code, product_id, supplier_product_id, _cursor_id in rows:
        adapter = get_adapter(str(supplier_code))
        if not adapter or not adapter.is_available():
            stats["unavailable"] += 1
            continue

        try:
            with get_db() as db:
                compliance = _snapshot_compliance(
                    db,
                    supplier_id=int(supplier_id),
                    supplier_product_id=str(supplier_product_id),
                )
                previous = {
                    str(row.supplier_variant_id or "__default__"): {
                        "offer_id": int(row.id), "facts": _offer_facts(row),
                    }
                    for row in db.query(OSSupplierOffer).filter(
                        OSSupplierOffer.supplier_id == int(supplier_id),
                        OSSupplierOffer.product_id == int(product_id),
                        OSSupplierOffer.supplier_product_id == str(supplier_product_id),
                    ).all()
                }

            normalized = adapter.get_product(str(supplier_product_id))
            if normalized is None:
                stats["missing_remote"] += 1
                continue

            catalog_item = _catalog_item_from_candidate(normalized)
            result = ingest_supplier_catalog_item(
                catalog_item,
                product_id=int(product_id),
                update_product_fields=False,
            )
            if not result.get("ok"):
                raise ValueError(str(result.get("error") or "supplier ingest failed"))

            _restore_compliance(
                supplier_id=int(supplier_id),
                supplier_product_id=str(supplier_product_id),
                snapshot=compliance,
            )
            stats["facts_changed"] += _record_supplier_changes(
                tenant_id=int(tenant_id), supplier_id=int(supplier_id),
                product_id=int(product_id), source_id=str(supplier_product_id),
                previous=previous,
            )
            stats["synced"] += 1
            stats["offers_updated"] += len(result.get("offer_ids") or [])
        except Exception as exc:
            stats["failed"] += 1
            errors.append({
                "supplier_code": str(supplier_code),
                "supplier_product_id": str(supplier_product_id),
                "error": f"{type(exc).__name__}: {exc}"[:500],
            })

    return {
        "ok": stats["failed"] == 0,
        "tenant_id": int(tenant_id),
        "supplier_codes": sorted(requested),
        "source": "auto" if is_auto else "manual",
        "start_after": cursor,
        "next_cursor": next_cursor,
        **stats,
        "errors": errors[:100],
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }
