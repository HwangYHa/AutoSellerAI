"""Verified multi-supplier failover proposals and execution."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.automation_engine import create_ai_action_proposal
from app.os.learning import proposal_confidence
from app.os.models import OSListing, OSListingVariant, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification


FRESHNESS_HOURS = 72
MIN_COST_ADVANTAGE_BPS = 1000


def _landed_cost(offer: OSSupplierOffer) -> int | None:
    if offer.supply_price_krw is None or offer.shipping_fee_krw is None:
        return None
    return int(offer.supply_price_krw) + int(offer.shipping_fee_krw)


def _eligible(
    offer: OSSupplierOffer,
    verification: OSOfferVerification | None,
    *,
    now: datetime,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if str(offer.status or "") != "active":
        reasons.append("offer_inactive")
    if verification is None or not verification.dropship_order_ready():
        reasons.append("verification_incomplete")
    if verification is None or not verification.stock_known or offer.stock_qty is None:
        reasons.append("stock_unknown")
    elif int(offer.stock_qty) <= 0:
        reasons.append("sold_out")
    if _landed_cost(offer) is None:
        reasons.append("cost_unknown")
    synced = offer.last_synced_at or offer.updated_at
    if synced is None or synced < now - timedelta(hours=FRESHNESS_HOURS):
        reasons.append("stale")
    return not reasons, reasons


def _candidate_rows(db, listing_variant: OSListingVariant):
    query = (
        db.query(OSSupplierOffer, OSOfferVerification, OSSupplier)
        .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
        .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
        .filter(OSSupplierOffer.status == "active")
    )
    if listing_variant.variant_id is not None:
        query = query.filter(OSSupplierOffer.variant_id == int(listing_variant.variant_id))
    else:
        listing = db.get(OSListing, int(listing_variant.listing_id))
        if listing is None:
            return []
        query = query.filter(
            OSSupplierOffer.product_id == int(listing.product_id),
            OSSupplierOffer.variant_id.is_(None),
        )
    return query.order_by(OSSupplierOffer.id.asc()).all()


def evaluate_supplier_failover(
    *,
    tenant_id: int,
    listing_variant_id: int | None = None,
    create_proposals: bool = True,
    limit: int = 200,
) -> dict[str, Any]:
    """Evaluate active offer health and propose verified failovers.

    No supplier/marketplace mutation happens here. Proposal creation is durable,
    but execution still requires Approval -> Outbox -> dangerous worker.
    """
    now = datetime.utcnow()
    proposals: list[dict[str, Any]] = []
    evaluated: list[dict[str, Any]] = []

    with get_db() as db:
        query = (
            db.query(OSListingVariant, OSListing)
            .join(OSListing, OSListing.id == OSListingVariant.listing_id)
            .join(OSProduct, OSProduct.id == OSListing.product_id)
            .filter(
                OSListing.tenant_id == int(tenant_id),
                OSProduct.fulfillment_mode == "dropship",
            )
        )
        if listing_variant_id is not None:
            query = query.filter(OSListingVariant.id == int(listing_variant_id))
        rows = query.order_by(OSListingVariant.id.asc()).limit(max(1, min(int(limit), 1000))).all()

        snapshots: list[dict[str, Any]] = []
        for listing_variant, listing in rows:
            candidates = _candidate_rows(db, listing_variant)
            current = None
            alternatives: list[tuple[OSSupplierOffer, OSOfferVerification | None, OSSupplier]] = []
            for row in candidates:
                if listing_variant.active_supplier_offer_id and int(row[0].id) == int(listing_variant.active_supplier_offer_id):
                    current = row
                else:
                    alternatives.append(row)

            current_ok = False
            current_reasons = ["no_active_offer"]
            current_cost = None
            if current:
                current_ok, current_reasons = _eligible(current[0], current[1], now=now)
                current_cost = _landed_cost(current[0])

            eligible_alts = []
            for offer, verification, supplier in alternatives:
                ok, reasons = _eligible(offer, verification, now=now)
                if not ok:
                    continue
                eligible_alts.append((offer, verification, supplier, _landed_cost(offer)))
            eligible_alts.sort(key=lambda row: (int(row[3] or 10**18), int(row[0].lead_time_days or 0), int(row[0].id)))

            best = eligible_alts[0] if eligible_alts else None
            trigger = ""
            advantage_bps = 0
            if best:
                best_cost = int(best[3] or 0)
                if not current_ok:
                    trigger = "active_offer_unavailable"
                elif current_cost and current_cost > 0 and best_cost < current_cost:
                    advantage_bps = (current_cost - best_cost) * 10_000 // current_cost
                    if advantage_bps >= MIN_COST_ADVANTAGE_BPS:
                        trigger = "cost_advantage"
                else:
                    advantage_bps = 0
            else:
                advantage_bps = 0

            snapshot = {
                "listing_variant_id": int(listing_variant.id),
                "listing_id": int(listing.id),
                "product_id": int(listing.product_id),
                "platform": str(listing.platform or ""),
                "external_item_id": str(listing_variant.external_item_id or ""),
                "active_offer_id": int(listing_variant.active_supplier_offer_id) if listing_variant.active_supplier_offer_id else None,
                "active_offer_ready": current_ok,
                "active_offer_reasons": current_reasons,
                "active_landed_cost_krw": current_cost,
                "alternative_count": len(eligible_alts),
                "trigger": trigger,
            }
            if best:
                offer, verification, supplier, best_cost = best
                snapshot["recommended"] = {
                    "offer_id": int(offer.id),
                    "supplier_code": str(supplier.code or ""),
                    "landed_cost_krw": int(best_cost or 0),
                    "stock_qty": int(offer.stock_qty or 0),
                    "last_synced_at": offer.last_synced_at,
                    "verification_status": str(verification.verification_status or "") if verification else "",
                    "cost_advantage_bps": int(advantage_bps),
                }
            snapshots.append(snapshot)

        # close DB before proposal creation, which owns its own transaction
        evaluated = snapshots

    if create_proposals:
        for row in evaluated:
            rec = row.get("recommended") or {}
            if not row.get("trigger") or not rec:
                continue
            confidence = proposal_confidence(
                tenant_id=int(tenant_id),
                product_id=int(row["product_id"]),
                verification_score=100,
                expected_benefit_bps=int(rec.get("cost_advantage_bps") or 0),
            )
            proposal = create_ai_action_proposal(
                tenant_id=int(tenant_id),
                proposal_key=(
                    f"supplier-failover:{row['listing_variant_id']}:"
                    f"{row.get('active_offer_id') or 0}:{rec['offer_id']}"
                ),
                source="supplier-failover",
                title="검증 공급처 전환 제안",
                summary=(
                    f"{row['platform']} 옵션 {row['external_item_id']}의 공급처를 "
                    f"offer {row.get('active_offer_id') or '-'} → {rec['offer_id']}로 전환 제안"
                ),
                action_type="supplier.offer.switch",
                payload={
                    "listing_variant_id": int(row["listing_variant_id"]),
                    "from_offer_id": int(row.get("active_offer_id") or 0),
                    "to_offer_id": int(rec["offer_id"]),
                },
                evidence={**row, "confidence": confidence},
                risk_level="high" if row["trigger"] == "active_offer_unavailable" else "medium",
                status="approval_required",
            )
            proposals.append(proposal)

    return {
        "ok": True,
        "evaluated": len(evaluated),
        "proposal_count": len(proposals),
        "items": evaluated,
        "proposals": proposals,
        "freshness_hours": FRESHNESS_HOURS,
        "min_cost_advantage_bps": MIN_COST_ADVANTAGE_BPS,
    }


def execute_supplier_offer_switch(
    *,
    tenant_id: int,
    listing_variant_id: int,
    from_offer_id: int,
    to_offer_id: int,
) -> dict[str, Any]:
    """Revalidate target offer immediately before changing the active mapping."""
    now = datetime.utcnow()
    with get_db() as db:
        listing_variant = (
            db.query(OSListingVariant)
            .join(OSListing, OSListing.id == OSListingVariant.listing_id)
            .join(OSProduct, OSProduct.id == OSListing.product_id)
            .filter(
                OSListingVariant.id == int(listing_variant_id),
                OSListing.tenant_id == int(tenant_id),
                OSProduct.fulfillment_mode == "dropship",
            )
            .first()
        )
        if listing_variant is None:
            raise LookupError("ListingVariant를 찾을 수 없습니다.")
        current_id = int(listing_variant.active_supplier_offer_id or 0)
        if int(from_offer_id or 0) != current_id:
            raise ValueError(
                f"활성 공급처가 승인 시점 이후 변경되었습니다: {current_id} != {int(from_offer_id or 0)}"
            )

        target = (
            db.query(OSSupplierOffer, OSOfferVerification, OSSupplier)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(OSSupplierOffer.id == int(to_offer_id))
            .first()
        )
        if target is None:
            raise LookupError("대체 SupplierOffer를 찾을 수 없습니다.")
        offer, verification, supplier = target
        if listing_variant.variant_id is not None and int(offer.variant_id or 0) != int(listing_variant.variant_id):
            raise ValueError("대체 SupplierOffer의 옵션 식별자가 일치하지 않습니다.")
        ok, reasons = _eligible(offer, verification, now=now)
        if not ok:
            raise ValueError("대체 SupplierOffer가 더 이상 주문 가능하지 않습니다: " + ",".join(reasons))

        listing_variant.active_supplier_offer_id = int(offer.id)
        db.commit()
        return {
            "ok": True,
            "listing_variant_id": int(listing_variant.id),
            "from_offer_id": current_id or None,
            "to_offer_id": int(offer.id),
            "supplier_code": str(supplier.code or ""),
            "landed_cost_krw": int(_landed_cost(offer) or 0),
            "stock_qty": int(offer.stock_qty or 0),
        }
