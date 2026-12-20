"""Read-only audits of real supplier mappings and change history.

No schema migration, DDL, sync, catalog ingestion, or remote API calls in the
default audit path. Identifiers and aggregate counts are returned, never secrets.
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.models import (
    OSAuditEvent, OSBackgroundTask, OSProduct, OSSupplier, OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.suppliers.registry import supplier_codes

SUPPORTED = frozenset(supplier_codes())
CHANGE_ACTION = "supplier.offer.facts.changed"


def supplier_live_data_audit(*, tenant_id: int = 1, sample_limit: int = 15) -> dict[str, Any]:
    """Audit persisted facts without altering production records."""
    tid = int(tenant_id)
    sample_limit = max(1, min(int(sample_limit), 100))
    with get_db() as db:
        dropship = db.query(OSProduct.id).filter(
            OSProduct.tenant_id == tid, OSProduct.fulfillment_mode == "dropship",
        ).all()
        dropship_ids = {int(row[0]) for row in dropship}
        suppliers = {int(row.id): str(row.code or "") for row in db.query(OSSupplier).all()}
        rows = (
            db.query(OSSupplierOffer, OSOfferVerification, OSProduct.tenant_id)
            .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .filter(OSProduct.tenant_id == tid, OSSupplierOffer.status == "active")
            .all()
        )
        per_supplier: dict[str, Counter] = defaultdict(Counter)
        live_ids: set[int] = set()
        seen_identities: dict[tuple[str, str, str], int] = {}
        problem_offer_ids: list[int] = []
        duplicate_identity: list[dict[str, Any]] = []
        for offer, verified, _ in rows:
            code = suppliers.get(int(offer.supplier_id), "")
            if code not in SUPPORTED:
                continue  # Imported marketplace placeholders are not real suppliers.
            pid = int(offer.product_id)
            live_ids.add(pid)
            stats = per_supplier[code]
            stats["offers"] += 1
            identity = (code, str(offer.supplier_product_id), str(offer.supplier_variant_id or ""))
            existing = seen_identities.get(identity)
            if existing is not None and existing != pid:
                stats["duplicate_cross_product"] += 1
                if len(duplicate_identity) < sample_limit:
                    duplicate_identity.append({
                        "supplier": code, "existing_product_id": existing,
                        "conflicting_product_id": pid,
                    })
            else:
                seen_identities[identity] = pid
            issues = []
            if offer.supply_price_krw is None or offer.supply_price_krw <= 0:
                stats["price_unknown"] += 1
                issues.append("PRICE_UNKNOWN")
            if offer.shipping_fee_krw is None:
                stats["shipping_unknown"] += 1
                issues.append("SHIPPING_UNKNOWN")
            if offer.stock_qty is None:
                stats["stock_unknown"] += 1
                issues.append("STOCK_UNKNOWN")
            elif offer.stock_qty < 1:
                stats["out_of_stock"] += 1
            if offer.moq is None:
                stats["moq_unknown"] += 1
                issues.append("MOQ_UNKNOWN")
            elif offer.moq != 1:
                stats["moq_not_one"] += 1
                issues.append("MOQ_NOT_ONE")
            if not verified or not verified.dropship_order_ready():
                stats["verification_pending"] += 1
                issues.append("NOT_VERIFIED")
            if issues and len(problem_offer_ids) < sample_limit and offer.id not in problem_offer_ids:
                problem_offer_ids.append(int(offer.id))

        unlinked = sorted(dropship_ids - live_ids)
        return {
            "ok": True, "read_only": True, "tenant_id": tid,
            "total_dropship_products": len(dropship_ids),
            "linked_dropship_products": len(dropship_ids & live_ids),
            "unlinked_dropship_products": len(unlinked),
            "active_real_offers": sum(row["offers"] for row in per_supplier.values()),
            "sample_unlinked_product_ids": unlinked[:sample_limit],
            "sample_problem_offer_ids": problem_offer_ids,
            "cross_product_duplicate_count": sum(row["duplicate_cross_product"] for row in per_supplier.values()),
            "duplicate_identity_sample": duplicate_identity,
            "suppliers": [
                {"code": code, **{key: int(stats[key]) for key in (
                    "offers", "price_unknown", "shipping_unknown", "stock_unknown",
                    "out_of_stock", "moq_unknown", "moq_not_one",
                    "verification_pending", "duplicate_cross_product",
                )}}
                for code, stats in sorted(per_supplier.items())
            ],
            "note": "기존 DB에서만 검증했습니다. 실제 API 응답 대조는 별도 선택 실행이며, 자동 연결을 수행하지 않습니다.",
        }


def supplier_sync_history(*, tenant_id: int = 1, limit: int = 30) -> dict[str, Any]:
    """Historical supplier refresh journal and append-only commercial fact changes."""
    tid = int(tenant_id)
    limit = max(1, min(int(limit), 100))
    with get_db() as db:
        runs = (
            db.query(OSBackgroundTask).filter(
                OSBackgroundTask.tenant_id == tid,
                OSBackgroundTask.task_type == "supplier_offer_sync",
            ).order_by(OSBackgroundTask.id.desc()).limit(limit).all()
        )
        change_events = (
            db.query(OSAuditEvent).filter(
                OSAuditEvent.tenant_id == tid,
                OSAuditEvent.action == CHANGE_ACTION,
            ).order_by(OSAuditEvent.id.desc()).limit(limit * 3).all()
        )
        formatted_runs = []
        for task in runs:
            try:
                data = json.loads(task.result_json or "{}")
                stats = data.get("supplier_sync") if isinstance(data, dict) else None
                if not isinstance(stats, dict):
                    stats = {}
            except (ValueError, TypeError):
                stats = {}
            formatted_runs.append({
                "id": int(task.id), "status": str(task.status),
                "started_at": task.started_at.isoformat() if task.started_at else None,
                "finished_at": task.finished_at.isoformat() if task.finished_at else None,
                "targets": int(stats.get("targets") or 0),
                "synced": int(stats.get("synced") or 0),
                "unavailable": int(stats.get("unavailable") or 0),
                "failed": int(stats.get("failed") or 0),
                "facts_changed": int(stats.get("facts_changed") or 0),
                "source": str(stats.get("source") or "legacy"),
                "start_after": int(stats.get("start_after") or 0),
                "next_cursor": int(stats.get("next_cursor") or 0),
            })
        history = []
        for entry in change_events:
            try:
                payload = json.loads(entry.data_json or "{}")
                before = payload.get("before") or {}
                after = payload.get("after") or {}
                if not isinstance(before, dict) or not isinstance(after, dict):
                    continue
            except (ValueError, TypeError):
                continue
            safe_fields = ("supply_price_krw", "shipping_fee_krw", "stock_qty", "moq",
                           "lead_time_days", "status")
            history.append({
                "id": int(entry.id), "offer_id": entry.entity_id,
                "product_id": payload.get("product_id"),
                "supplier_id": payload.get("supplier_id"),
                "event": str(payload.get("change_type") or "updated"),
                "changed_fields": [key for key in safe_fields if before.get(key) != after.get(key)],
                "before": {key: before.get(key) for key in safe_fields if key in before},
                "after": {key: after.get(key) for key in safe_fields if key in after},
                "created_at": entry.created_at.isoformat() if entry.created_at else None,
            })
    return {"ok": True, "runs": formatted_runs, "changes": history,
            "run_count": len(formatted_runs), "change_count": len(history)}


def classify_supplier_remote_offer(
    *, raw_id: str, saved_price: int | None, saved_shipping: int | None,
    saved_stock: int | None, saved_moq: int | None,
    remote: Any, evidence: dict[str, Any] | None = None,
    saved_evidence: dict[str, bool] | None = None,
) -> tuple[str, list[str]]:
    """Classify a provider's exact item without falsely accepting unknown facts.

    MATCH means identical identity and *observed* price, shipping, stock, MOQ
    and option identity. Unknown stored or API facts cannot silently equal 0.
    """
    if remote is None:
        return "MISSING_REMOTE", []
    if str(remote.raw_id) != str(raw_id):
        return "IDENTITY_MISMATCH", ["supplier_product_id"]

    proof = evidence or {}
    required = ("price_known", "shipping_fee_known", "stock_known",
                "moq_known", "variant_identity_verified")
    remote_missing = [key for key in required if not proof.get(key)]
    if remote_missing:
        return "INCOMPLETE_REMOTE", remote_missing

    if proof.get("moq") != 1:
        return "MOQ_NOT_ONE", ["moq"]
    if proof.get("stock_qty") is None or int(proof["stock_qty"]) < 1:
        return "OUT_OF_STOCK", ["stock_qty"]

    saved_missing = []
    # A stored numeric 0 without the associated known flag is NOT evidence.
    # Sample is not ready if the verification row is absent.
    for key in required:
        if not (saved_evidence or {}).get(key):
            saved_missing.append(key)
    if saved_price is None or int(saved_price) <= 0:
        saved_missing.append("supply_price_krw")
    if saved_shipping is None or int(saved_shipping) < 0:
        saved_missing.append("shipping_fee_krw")
    if saved_stock is None:
        saved_missing.append("stock_qty")
    if saved_moq is None:
        saved_missing.append("moq")
    if saved_missing:
        return "INCOMPLETE_SAVED", saved_missing

    changed = []
    if int(saved_price) != int(round(float(remote.supply_price))):
        changed.append("supply_price_krw")
    if int(saved_shipping) != int(proof["shipping_fee_krw"]):
        changed.append("shipping_fee_krw")
    if int(saved_stock) != int(proof["stock_qty"]):
        changed.append("stock_qty")
    if int(saved_moq) != int(proof["moq"]):
        changed.append("moq")
    return ("DIFFERENT", changed) if changed else ("MATCH", [])


def supplier_remote_sample(*, tenant_id: int = 1, per_supplier: int = 1) -> dict[str, Any]:
    """Explicit read-only API sampling, with fail-closed commercial fact proof.

    Diagnostic statuses are non-sensitive and writes/ingestion are prohibited.
    A provider with no existing link is never counted as verified.
    """
    from app.suppliers.registry import get_adapter
    from app.os.supplier_mapping_service import _candidate_evidence

    per_supplier = max(1, min(int(per_supplier), 3))
    with get_db() as db:
        rows = (
            db.query(OSSupplier.code, OSSupplierOffer.supplier_product_id,
                     OSSupplierOffer.supply_price_krw,
                     OSSupplierOffer.shipping_fee_krw,
                     OSSupplierOffer.stock_qty, OSSupplierOffer.moq,
                     OSOfferVerification.price_known,
                     OSOfferVerification.shipping_fee_known,
                     OSOfferVerification.stock_known,
                     OSOfferVerification.moq_known,
                     OSOfferVerification.variant_identity_verified)
            .join(OSSupplierOffer, OSSupplierOffer.supplier_id == OSSupplier.id)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .join(OSProduct, OSProduct.id == OSSupplierOffer.product_id)
            .filter(OSProduct.tenant_id == int(tenant_id),
                    OSSupplier.code.in_(sorted(SUPPORTED)),
                    OSSupplierOffer.status == "active")
            .order_by(OSSupplier.code.asc(), OSSupplierOffer.id.asc()).all()
        )
    batches: dict[str, list] = defaultdict(list)
    for code, raw_id, price, shipping, stock, moq, pk, sk, stk, mk, vk in rows:
        if len(batches[code]) < per_supplier and str(raw_id) not in {x[0] for x in batches[code]}:
            batches[code].append((
                str(raw_id), price, shipping, stock, moq,
                {"price_known": bool(pk), "shipping_fee_known": bool(sk),
                 "stock_known": bool(stk), "moq_known": bool(mk),
                 "variant_identity_verified": bool(vk)},
            ))

    results: list[dict[str, Any]] = []
    for code in sorted(SUPPORTED):
        adapter = get_adapter(code)
        if not adapter or not adapter.is_available():
            results.append({"supplier": code, "status": "UNCONFIGURED", "checked": 0})
            continue
        if code not in batches:
            results.append({"supplier": code, "status": "NO_LINKED_SAMPLE", "checked": 0})
            continue

        for raw_id, saved_price, saved_shipping, saved_stock, saved_moq, stored_proof in batches[code]:
            try:
                remote = adapter.get_product(raw_id)
                status, fields = classify_supplier_remote_offer(
                    raw_id=raw_id,
                    saved_price=saved_price,
                    saved_shipping=saved_shipping,
                    saved_stock=saved_stock,
                    saved_moq=saved_moq,
                    remote=remote,
                    evidence=_candidate_evidence(remote) if remote else None,
                    saved_evidence=stored_proof,
                )
                results.append({"supplier": code, "status": status,
                                "changed_fields": fields, "checked": 1})
            except Exception as exc:
                results.append({"supplier": code, "status": "API_ERROR",
                                "error_type": type(exc).__name__, "checked": 1})
    success = bool(results) and all(row["status"] == "MATCH" for row in results)
    return {"ok": success, "read_only": True,
            "remote_requests": sum(x["checked"] for x in results),
            "results": results,
            "note": "공급처 상태·공급가·배송비·재고·MOQ·옵션 근거를 확인합니다. DB는 변경하지 않았습니다."}
