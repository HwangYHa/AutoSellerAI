"""Inventory operations workspace services.

All bulk policy changes are local Canonical DB writes with audit records.
Marketplace stock changes are proposals only and always require Approval ->
Outbox -> Worker before any external mutation.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.automation_engine import create_ai_action_proposal
from app.os.commerce_automation_models import OSInventoryAutomationState
from app.os.commerce_ops_models import OSInventoryPolicy
from app.os.live_ops_read_model import inventory_board
from app.os.models import (
    OSAuditEvent,
    OSListing,
    OSListingVariant,
    OSProduct,
)
from app.os.schema import ensure_os_schema


def update_inventory_policies(
    *,
    tenant_id: int,
    product_ids: list[int],
    actor: str,
    safety_stock: int | None = None,
    reserved_qty: int | None = None,
    auto_soldout: bool | None = None,
    sellable: bool | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Bulk update local inventory safety policies without external mutations."""
    ensure_os_schema()
    tid = int(tenant_id)
    selected = sorted({int(value) for value in product_ids if int(value) > 0})
    if not selected:
        raise ValueError("하나 이상의 상품을 선택해주세요.")
    if len(selected) > 200:
        raise ValueError("한 번에 최대 200개 상품까지 처리할 수 있습니다.")
    if safety_stock is not None and int(safety_stock) < 0:
        raise ValueError("안전재고는 0 이상이어야 합니다.")
    if reserved_qty is not None and int(reserved_qty) < 0:
        raise ValueError("예약재고는 0 이상이어야 합니다.")

    actor_name = str(actor or "user")[:120]
    note_value = str(note or "")[:500] if note is not None else None
    updated_ids: list[int] = []
    missing_ids: list[int] = []

    with get_db() as db:
        products = {
            int(row.id): row
            for row in db.query(OSProduct).filter(
                OSProduct.tenant_id == tid,
                OSProduct.id.in_(selected),
            ).all()
        }

        for product_id in selected:
            product = products.get(product_id)
            if product is None:
                missing_ids.append(product_id)
                continue

            row = db.query(OSInventoryPolicy).filter_by(product_id=product_id).first()
            if row is None:
                row = OSInventoryPolicy(
                    product_id=product_id,
                    safety_stock=0,
                    reserved_qty=0,
                    auto_soldout=False,
                    sellable=True,
                    note="",
                )
                db.add(row)
                db.flush()

            before = {
                "safety_stock": int(row.safety_stock or 0),
                "reserved_qty": int(row.reserved_qty or 0),
                "auto_soldout": bool(row.auto_soldout),
                "sellable": bool(row.sellable),
                "note": str(row.note or ""),
            }

            if safety_stock is not None:
                row.safety_stock = int(safety_stock)
            if reserved_qty is not None:
                row.reserved_qty = int(reserved_qty)
            if auto_soldout is not None:
                row.auto_soldout = bool(auto_soldout)
            if sellable is not None:
                row.sellable = bool(sellable)
            if note_value is not None:
                row.note = note_value

            after = {
                "safety_stock": int(row.safety_stock or 0),
                "reserved_qty": int(row.reserved_qty or 0),
                "auto_soldout": bool(row.auto_soldout),
                "sellable": bool(row.sellable),
                "note": str(row.note or ""),
            }
            if before == after:
                continue

            db.add(OSAuditEvent(
                tenant_id=tid,
                actor=actor_name,
                action="inventory.policy.update",
                entity_type="product",
                entity_id=str(product_id),
                data_json=json.dumps(
                    {
                        "sku": str(product.sku or ""),
                        "before": before,
                        "after": after,
                        "marketplace_mutations_performed": 0,
                    },
                    ensure_ascii=False,
                    default=str,
                ),
            ))
            updated_ids.append(product_id)

        db.commit()

    return {
        "ok": True,
        "selected_products": len(selected),
        "updated": len(updated_ids),
        "updated_product_ids": updated_ids,
        "missing": len(missing_ids),
        "missing_product_ids": missing_ids,
        "marketplace_mutations_performed": 0,
    }


def create_inventory_stock_proposals(
    *,
    tenant_id: int,
    product_ids: list[int],
    requested_by: str = "inventory-workspace",
) -> dict[str, Any]:
    """Create stock-update proposals from verified, fresh inventory only."""
    ensure_os_schema()
    tid = int(tenant_id)
    selected = sorted({int(value) for value in product_ids if int(value) > 0})
    if not selected:
        raise ValueError("하나 이상의 상품을 선택해주세요.")
    if len(selected) > 200:
        raise ValueError("한 번에 최대 200개 상품까지 처리할 수 있습니다.")

    board = inventory_board(tid, limit=2000, product_ids=selected)
    by_product = {int(row["product_id"]): row for row in board["items"]}

    proposals: list[dict[str, Any]] = []
    skipped_products = 0
    variant_restore_blocked = 0

    with get_db() as db:
        listings = (
            db.query(OSListing)
            .filter(
                OSListing.tenant_id == tid,
                OSListing.product_id.in_(selected),
                OSListing.status.in_(["active", "paused", "pending_approval"]),
            )
            .order_by(OSListing.product_id.asc(), OSListing.id.asc())
            .all()
        )
        listing_ids = [int(row.id) for row in listings]
        variants_by_listing: dict[int, list[OSListingVariant]] = {}
        if listing_ids:
            for variant in db.query(OSListingVariant).filter(
                OSListingVariant.listing_id.in_(listing_ids)
            ).all():
                variants_by_listing.setdefault(int(variant.listing_id), []).append(variant)

    listings_by_product: dict[int, list[OSListing]] = {}
    for listing in listings:
        listings_by_product.setdefault(int(listing.product_id), []).append(listing)

    for product_id in selected:
        row = by_product.get(product_id)
        if not row or not bool(row.get("proposal_eligible")):
            skipped_products += 1
            continue

        action = str(row.get("proposal_action") or "")
        if action not in {"sold_out", "restore"}:
            skipped_products += 1
            continue

        observed_stock = row.get("observed_stock")
        sellable_stock = row.get("sellable_stock")
        if observed_stock is None or not bool(row.get("stock_verified")):
            skipped_products += 1
            continue
        if bool(row.get("is_stale")):
            skipped_products += 1
            continue

        target_qty = 0 if action == "sold_out" else max(1, int(sellable_stock or 0))
        product_proposals = 0

        for listing in listings_by_product.get(product_id, []):
            external_product_id = str(listing.external_product_id or "")
            if not external_product_id or external_product_id.startswith("__pending__:"):
                continue

            variants = variants_by_listing.get(int(listing.id), [])
            external_item_id = ""
            if action == "restore":
                # Aggregate supplier stock cannot be distributed safely across
                # multiple marketplace options without variant-level stock mapping.
                if len(variants) > 1:
                    variant_restore_blocked += 1
                    continue
                if len(variants) == 1:
                    external_item_id = str(variants[0].external_item_id or "")

            proposal = create_ai_action_proposal(
                tenant_id=tid,
                proposal_key=(
                    f"inventory-workspace:stock:{listing.id}:{action}:"
                    f"{target_qty}:{int(observed_stock)}"
                ),
                source=requested_by,
                title=f"{row['product_name']} 재고 변경 검토",
                summary=(
                    f"{listing.platform} {action} 제안 · "
                    f"검증재고 {int(observed_stock):,} · "
                    f"안전+예약 기준 {int(row.get('threshold_stock') or 0):,} · "
                    f"마켓 목표수량 {target_qty:,}"
                ),
                action_type="marketplace.stock.update",
                payload={
                    "listing_id": int(listing.id),
                    "product_id": product_id,
                    "platform": str(listing.platform or ""),
                    "account_key": str(listing.account_key or "default"),
                    "external_product_id": external_product_id,
                    "external_item_id": external_item_id,
                    "quantity": target_qty,
                    "inventory_action": action,
                    "observed_stock": int(observed_stock),
                    "safety_stock": int(row.get("safety_stock") or 0),
                    "reserved_qty": int(row.get("reserved_qty") or 0),
                },
                evidence={
                    "product_id": product_id,
                    "sku": str(row.get("sku") or ""),
                    "product_name": str(row.get("product_name") or ""),
                    "stock_verified": True,
                    "stock_status": str(row.get("stock_status") or ""),
                    "verified_stock_offer_count": int(
                        row.get("verified_stock_offer_count") or 0
                    ),
                    "real_offer_count": int(row.get("real_offer_count") or 0),
                    "observed_stock": int(observed_stock),
                    "sellable_stock": int(sellable_stock or 0),
                    "threshold_stock": int(row.get("threshold_stock") or 0),
                    "offer_last_synced_at": row.get("offer_last_synced_at"),
                    "risk": str(row.get("risk") or ""),
                    "inventory_action": action,
                    "marketplace_mutations_performed": 0,
                },
                risk_level="high",
                status="approval_required",
            )
            proposals.append(proposal)
            product_proposals += 1

        if product_proposals == 0:
            skipped_products += 1

    return {
        "ok": True,
        "selected_products": len(selected),
        "eligible_products": len({
            int(row["payload"]["product_id"])
            for row in proposals
            if isinstance(row.get("payload"), dict)
        }),
        "proposal_count": len(proposals),
        "proposal_ids": [int(row["id"]) for row in proposals],
        "approval_ids": [
            int(row["approval_id"])
            for row in proposals
            if row.get("approval_id")
        ],
        "skipped_products": skipped_products,
        "variant_restore_blocked": variant_restore_blocked,
        "marketplace_mutations_performed": 0,
    }


def finalize_inventory_stock_update(
    *,
    tenant_id: int,
    product_id: int,
    listing_id: int,
    inventory_action: str,
    observed_stock: int | None = None,
    actor: str = "worker",
) -> dict[str, Any]:
    """Finalize local inventory automation state after an approved stock command."""
    ensure_os_schema()
    tid = int(tenant_id)
    pid = int(product_id)
    lid = int(listing_id)
    action = str(inventory_action or "").strip().lower()
    if action not in {"sold_out", "restore"}:
        return {"ok": True, "updated": False}

    with get_db() as db:
        product = db.query(OSProduct).filter(
            OSProduct.id == pid,
            OSProduct.tenant_id == tid,
        ).first()
        listing = db.query(OSListing).filter(
            OSListing.id == lid,
            OSListing.product_id == pid,
            OSListing.tenant_id == tid,
        ).first()
        if product is None or listing is None:
            return {"ok": False, "updated": False, "error": "상품/Listing을 찾을 수 없습니다."}

        state = db.query(OSInventoryAutomationState).filter_by(product_id=pid).first()
        if state is None:
            state = OSInventoryAutomationState(product_id=pid)
            db.add(state)
            db.flush()

        state.auto_sold_out = action == "sold_out"
        state.last_action = action
        state.last_action_at = datetime.utcnow()
        state.last_error = ""
        if observed_stock is not None:
            state.last_observed_stock = max(0, int(observed_stock))
        if action == "sold_out":
            state.low_stock_confirmations = 0
        else:
            state.restock_confirmations = 0

        db.add(OSAuditEvent(
            tenant_id=tid,
            actor=str(actor or "worker")[:120],
            action=f"inventory.marketplace.{action}.finalized",
            entity_type="listing",
            entity_id=str(lid),
            data_json=json.dumps(
                {
                    "product_id": pid,
                    "listing_id": lid,
                    "platform": str(listing.platform or ""),
                    "observed_stock": observed_stock,
                    "auto_sold_out": bool(state.auto_sold_out),
                },
                ensure_ascii=False,
                default=str,
            ),
        ))
        db.commit()

    return {
        "ok": True,
        "updated": True,
        "product_id": pid,
        "listing_id": lid,
        "inventory_action": action,
        "auto_sold_out": action == "sold_out",
    }
