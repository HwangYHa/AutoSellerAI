"""Idempotent legacy -> Seller OS v3 migration bridge.

The bridge is deliberately one-way.  Existing integrations can keep writing legacy
rows while migration is in progress; Seller OS then reconciles them into the
canonical relational spine.  New application services should write v3 directly.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import text

from app.db import (
    Listing,
    Order,
    PlatformOrder,
    Product,
    SupplierRawProduct,
    get_db,
)
from app.os.commerce_ops_models import OSOrderOpsState
from app.os.domain_events import stage_workflow_event
from app.os.models import (
    OSFulfillment,
    OSListing,
    OSListingVariant,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSettlementLine,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.schema import ensure_os_schema
from app.suppliers.category import category_label
from app.os.state import (
    FULFILLMENT_STATES,
    ORDER_ITEM_STATES,
    ORDER_STATES,
    transition_to_reachable_status,
)


def _loads(value: str, default: Any) -> Any:
    try:
        parsed = json.loads(value or "")
        return parsed if parsed is not None else default
    except Exception:
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _supplier(db, code: str) -> OSSupplier:
    code = (code or "unknown").strip().lower()
    row = db.query(OSSupplier).filter_by(code=code).first()
    if row:
        return row
    names = {
        "ownerclan": "오너클랜",
        "domeggook": "도매꾹",
        "domemai": "도매매",
        "onchannel": "온채널",
        "domesin": "도매의신",
        "coupang_import": "쿠팡 가져오기",
        "smartstore_import": "스마트스토어 가져오기",
    }
    row = OSSupplier(code=code, name=names.get(code, code), enabled=not code.endswith("_import"))
    db.add(row)
    db.flush()
    return row


def _upsert_product(db, legacy: Product) -> OSProduct:
    row = db.query(OSProduct).filter_by(tenant_id=DEFAULT_TENANT_ID, sku=legacy.sku).first()
    category = category_label(legacy.category)
    previous_content = _loads(row.content_json, {}) if row else {}
    content = {
        **(previous_content if isinstance(previous_content, dict) else {}),
        "images": _loads(legacy.images, []),
        "detail_images": _loads(legacy.detail_images, []),
        "detail_html": legacy.detail_html or "",
        "legacy_product_id": legacy.id,
        "legacy_source": legacy.source,
        "legacy_source_id": legacy.source_id,
        "legacy_sell_price": int(round(float(legacy.sell_price or 0))),
    }
    if legacy.category and category != legacy.category:
        content["legacy_category_raw"] = legacy.category
    status_map = {"draft": "draft", "ready": "ready", "listed": "active"}
    if not row:
        row = OSProduct(
            sku=legacy.sku,
            name=legacy.name,
            brand=legacy.brand or "",
            category=category,
            origin=legacy.origin or "",
            material=legacy.material or "",
            status=status_map.get(legacy.status, "draft"),
            product_type="dropship",
            fulfillment_mode="dropship",
            content_json=_dumps(content),
        )
        db.add(row)
        db.flush()
    else:
        row.name = legacy.name
        row.brand = legacy.brand or ""
        row.category = category
        row.origin = legacy.origin or ""
        row.material = legacy.material or ""
        row.content_json = _dumps(content)

    # Keep one default variant when the legacy option model cannot be mapped safely.
    # Structured supplier variants can later replace this through direct v3 adapters.
    variant = db.query(OSProductVariant).filter_by(product_id=row.id, option_key="__default__").first()
    if not variant:
        variant = OSProductVariant(
            product_id=row.id,
            sku=f"{row.sku}-DEFAULT",
            option_key="__default__",
            option_json=_dumps({"legacy_options": _loads(legacy.options, [])}),
            status="active",
        )
        db.add(variant)
        db.flush()
    return row


def _product_maps(db) -> tuple[dict[int, OSProduct], dict[int, OSProductVariant]]:
    product_map: dict[int, OSProduct] = {}
    variant_map: dict[int, OSProductVariant] = {}
    for legacy in db.query(Product).all():
        p = _upsert_product(db, legacy)
        product_map[legacy.id] = p
        variant = db.query(OSProductVariant).filter_by(product_id=p.id, option_key="__default__").first()
        if variant:
            variant_map[legacy.id] = variant
    return product_map, variant_map


def _sync_offers(db, product_map: dict[int, OSProduct], variant_map: dict[int, OSProductVariant]) -> int:
    changed = 0
    raw_by_key = {
        (str(x.supplier_id or ""), str(x.raw_id or "")): x
        for x in db.query(SupplierRawProduct).all()
    }
    for legacy in db.query(Product).all():
        os_product = product_map[legacy.id]
        if str(os_product.fulfillment_mode or "dropship") != "dropship":
            # Internal/OEM/manual fulfillment intentionally has no supplier-order
            # dependency. Preserve any historical offers already present, but do
            # not recreate or refresh them from legacy supplier fields.
            continue
        supplier = _supplier(db, legacy.source)
        variant = variant_map.get(legacy.id)
        raw = raw_by_key.get((str(legacy.source or ""), str(legacy.source_id or "")))
        offer = db.query(OSSupplierOffer).filter_by(
            supplier_id=supplier.id,
            supplier_product_id=str(legacy.source_id or ""),
            supplier_variant_id="",
        ).first()
        raw_json = raw.raw_json if raw else "{}"
        stock = (
            int(raw.raw_stock)
            if raw is not None and raw.raw_stock is not None and int(raw.raw_stock) >= 0
            else None
        )
        moq = (
            max(1, int(raw.raw_moq_value))
            if raw is not None and raw.raw_moq_value is not None
            else None
        )
        legacy_supply = int(round(float(legacy.supply_price or 0)))
        supply_price = legacy_supply if legacy_supply > 0 else None
        if not offer:
            offer = OSSupplierOffer(
                supplier_id=supplier.id,
                product_id=os_product.id,
                variant_id=variant.id if variant else None,
                supplier_product_id=str(legacy.source_id or ""),
                supplier_variant_id="",
                source_url=legacy.source_url or "",
                supply_price_krw=supply_price,
                shipping_fee_krw=None,
                stock_qty=stock,
                moq=moq,
                status="active",
                raw_json=raw_json,
                last_synced_at=raw.updated_at if raw else legacy.updated_at,
            )
            db.add(offer)
            changed += 1
        else:
            offer.product_id = os_product.id
            offer.variant_id = variant.id if variant else None
            offer.supply_price_krw = supply_price
            offer.shipping_fee_krw = None
            offer.stock_qty = stock
            offer.moq = moq
            offer.raw_json = raw_json
    return changed


def _sync_listings(db, product_map: dict[int, OSProduct], variant_map: dict[int, OSProductVariant]) -> tuple[int, dict[int, OSListing]]:
    changed = 0
    listing_map: dict[int, OSListing] = {}
    for legacy in db.query(Listing).all():
        product = product_map.get(legacy.product_id)
        if not product:
            continue
        row = db.query(OSListing).filter_by(product_id=product.id, platform=legacy.platform, account_key="default").first()
        mapped_status = "active" if legacy.status == "success" else "failed" if legacy.status == "failed" else "draft"
        if not row:
            row = OSListing(
                product_id=product.id,
                platform=legacy.platform,
                account_key="default",
                external_product_id=str(legacy.platform_id or ""),
                status=mapped_status,
                sale_price_krw=int(_loads(product.content_json, {}).get("legacy_sell_price", 0) or 0),
                title=product.name,
                error=legacy.error or "",
                last_synced_at=legacy.created_at,
            )
            db.add(row)
            db.flush()
            changed += 1
        else:
            if legacy.platform_id:
                row.external_product_id = str(legacy.platform_id)
            row.status = mapped_status
            row.error = legacy.error or ""
        listing_map[legacy.id] = row

        # Seed a listing variant with the best external item identity available.
        variant = variant_map.get(legacy.product_id)
        external_item_id = ""
        try:
            from app.services.data_graph import MarketplaceIdentity
            identity_priority = ["vendor_item_id", "channel_product_no", "seller_product_item_id"]
            for identity_type in identity_priority:
                ident = db.query(MarketplaceIdentity).filter_by(
                    listing_id=legacy.id,
                    platform=legacy.platform,
                    identity_type=identity_type,
                ).first()
                if ident and ident.identity_value:
                    external_item_id = str(ident.identity_value)
                    break
        except Exception:
            pass
        if external_item_id:
            lv = db.query(OSListingVariant).filter_by(listing_id=row.id, external_item_id=external_item_id).first()
            if not lv:
                db.add(OSListingVariant(
                    listing_id=row.id,
                    variant_id=variant.id if variant else None,
                    external_item_id=external_item_id,
                    sale_price_krw=row.sale_price_krw,
                    status="active" if row.status == "active" else "paused",
                    last_synced_at=row.last_synced_at,
                ))
    return changed, listing_map


def _find_os_listing(db, platform: str, product_id: int | None) -> OSListing | None:
    if not product_id:
        return None
    return db.query(OSListing).filter_by(product_id=product_id, platform=platform, account_key="default").first()


def _sync_orders(db, product_map: dict[int, OSProduct], variant_map: dict[int, OSProductVariant]) -> tuple[int, int]:
    orders_changed = items_changed = 0
    status_map = {
        "new": "new",
        "fulfilling": "fulfilling",
        "shipped": "shipped",
        "completed": "completed",
        "cancelled": "cancelled",
        "market_review": "exception",
    }

    def reconcile_state(row, machine, target: str, *, entity_type: str, metadata: dict[str, Any]) -> None:
        if str(row.status or "") == str(target or ""):
            return
        try:
            transition_to_reachable_status(
                db,
                row,
                machine,
                target,
                entity_type=entity_type,
                actor="legacy-order-sync",
                reason="marketplace order observation",
                metadata=metadata,
            )
        except ValueError as exc:
            tenant_id = int(getattr(row, "tenant_id", 1) or 1)
            stage_workflow_event(
                db,
                tenant_id=tenant_id,
                workflow_event_type=f"{entity_type}.observation.conflict",
                aggregate_type=entity_type,
                aggregate_id=int(row.id),
                facts={
                    **metadata,
                    "current_state": str(row.status or ""),
                    "observed_state": str(target or ""),
                    "error": str(exc),
                },
            )

    legacy_orders = db.query(PlatformOrder).all()
    box_line_counts = Counter(
        (str(legacy.platform_order_id), legacy.vendor_item_id)
        for legacy in legacy_orders
        if legacy.platform == "coupang" and str(legacy.platform_item_id or "").startswith("box:")
    )
    by_order: dict[tuple[str, str], set[str]] = {}
    for legacy in legacy_orders:
        key = (legacy.platform, str(legacy.platform_order_id))
        by_order.setdefault(key, set()).add(status_map.get(str(legacy.status or ""), "new"))

    for legacy in legacy_orders:
        item_observation = status_map.get(str(legacy.status or ""), "new")
        states = by_order[(legacy.platform, str(legacy.platform_order_id))]
        observed_order_status = next(
            status for status in ("exception", "new", "fulfilling", "shipped", "completed", "cancelled")
            if status in states
        )
        order = db.query(OSSalesOrder).filter_by(
            tenant_id=DEFAULT_TENANT_ID,
            platform=legacy.platform,
            account_key="default",
            external_order_id=str(legacy.platform_order_id),
        ).first()
        created_order = order is None
        if not order:
            order = OSSalesOrder(
                platform=legacy.platform,
                account_key="default",
                external_order_id=str(legacy.platform_order_id),
                status=observed_order_status,
                buyer_name=legacy.buyer_name or "",
                receiver_name=legacy.receiver_name or "",
                receiver_phone=legacy.receiver_phone or "",
                shipping_address=legacy.shipping_address or "",
                shipping_message=legacy.shipping_message or "",
                ordered_at=legacy.ordered_at,
            )
            db.add(order)
            db.flush()
            orders_changed += 1
            stage_workflow_event(
                db,
                tenant_id=int(order.tenant_id or 1),
                workflow_event_type="order.collected",
                aggregate_type="order",
                aggregate_id=int(order.id),
                facts={
                    "order_id": int(order.id),
                    "platform": str(order.platform or ""),
                    "external_order_id": str(order.external_order_id or ""),
                    "status": str(order.status or ""),
                    "ordered_at": order.ordered_at,
                },
                event_key=f"workflow:order-collected:{int(order.id)}",
            )
        else:
            order.buyer_name = legacy.buyer_name or order.buyer_name
            order.receiver_name = legacy.receiver_name or order.receiver_name
            order.receiver_phone = legacy.receiver_phone or order.receiver_phone
            order.shipping_address = legacy.shipping_address or order.shipping_address
            order.shipping_message = legacy.shipping_message or order.shipping_message
            reconcile_state(
                order,
                ORDER_STATES,
                observed_order_status,
                entity_type="order",
                metadata={
                    "platform": str(order.platform or ""),
                    "external_order_id": str(order.external_order_id or ""),
                    "legacy_status": str(legacy.status or ""),
                },
            )

        os_product = product_map.get(legacy.product_id or -1)
        variant = variant_map.get(legacy.product_id or -1)
        listing = _find_os_listing(db, legacy.platform, os_product.id if os_product else None)
        external_item_id = str(
            legacy.platform_item_id or legacy.vendor_item_id or legacy.origin_product_no or legacy.id
        )
        listing_variant = None
        if listing:
            listing_variant = db.query(OSListingVariant).filter_by(
                listing_id=listing.id,
                external_item_id=legacy.vendor_item_id or external_item_id,
            ).first()
            if listing_variant is None and not legacy.vendor_item_id:
                candidates = db.query(OSListingVariant).filter_by(
                    listing_id=listing.id,
                ).all()
                if len(candidates) == 1:
                    listing_variant = candidates[0]

        if item_observation == "cancelled":
            desired_item_status = "cancelled"
        elif item_observation == "completed":
            desired_item_status = "completed"
        elif legacy.tracking_number or item_observation == "shipped":
            desired_item_status = "shipped"
        elif item_observation == "exception":
            desired_item_status = "exception"
        elif legacy.supplier_order_id or item_observation == "fulfilling":
            desired_item_status = "ordered"
        elif os_product:
            desired_item_status = "ready"
        else:
            desired_item_status = "exception"

        item = db.query(OSSalesOrderItem).filter_by(
            order_id=order.id,
            external_item_id=external_item_id,
        ).first()
        if (item is None and legacy.platform == "coupang" and external_item_id.startswith("box:")
                and box_line_counts[(order.external_order_id, legacy.vendor_item_id)] == 1):
            # Older lists left the line ID blank, so the bridge used the vendor
            # option or legacy row ID. Reuse the existing row and its approvals.
            candidates = db.query(OSSalesOrderItem).filter(
                OSSalesOrderItem.order_id == order.id,
                OSSalesOrderItem.external_item_id.in_([legacy.vendor_item_id, str(legacy.id)]),
            ).limit(2).all()
            if len(candidates) == 1:
                item = candidates[0]
                item.external_item_id = external_item_id
                db.flush()
        if item and item.product_id and desired_item_status == "exception" and item_observation != "exception":
            desired_item_status = "ready"
        if not item:
            item = OSSalesOrderItem(
                order_id=order.id,
                external_item_id=external_item_id,
                product_id=os_product.id if os_product else None,
                variant_id=variant.id if variant else None,
                listing_id=listing.id if listing else None,
                listing_variant_id=listing_variant.id if listing_variant else None,
                product_name=legacy.product_name or (os_product.name if os_product else ""),
                quantity=max(1, int(legacy.quantity or 1)),
                unit_sale_price_krw=int(round(float(legacy.unit_price or 0))),
                line_gross_krw=(
                    int(round(float(legacy.unit_price or 0)))
                    * max(1, int(legacy.quantity or 1))
                ),
                fulfillment_mode=(
                    str(os_product.fulfillment_mode or "dropship")
                    if os_product else "dropship"
                ),
                status=desired_item_status,
                exception_code="UNLINKED_PRODUCT" if not os_product else "",
            )
            db.add(item)
            db.flush()
            items_changed += 1
            stage_workflow_event(
                db,
                tenant_id=int(order.tenant_id or 1),
                workflow_event_type="order_item.collected",
                aggregate_type="order_item",
                aggregate_id=int(item.id),
                facts={
                    "order_item_id": int(item.id),
                    "order_id": int(order.id),
                    "platform": str(order.platform or ""),
                    "external_order_id": str(order.external_order_id or ""),
                    "external_item_id": str(item.external_item_id or ""),
                    "product_id": int(item.product_id) if item.product_id else None,
                    "quantity": int(item.quantity or 0),
                    "unit_sale_price_krw": int(item.unit_sale_price_krw or 0),
                    "status": str(item.status or ""),
                    "exception_code": str(item.exception_code or ""),
                },
                event_key=f"workflow:order-item-collected:{int(item.id)}",
            )
        else:
            if os_product:
                same_product = item.product_id == os_product.id
                item.product_id = os_product.id
                item.variant_id = variant.id if variant else (item.variant_id if same_product else None)
                item.listing_id = listing.id if listing else (item.listing_id if same_product else None)
                item.listing_variant_id = listing_variant.id if listing_variant else (item.listing_variant_id if same_product else None)
            item.product_name = legacy.product_name or item.product_name
            item.quantity = max(1, int(legacy.quantity or item.quantity or 1))
            item.unit_sale_price_krw = int(round(float(legacy.unit_price or item.unit_sale_price_krw or 0)))
            item.line_gross_krw = int(item.unit_sale_price_krw or 0) * int(item.quantity or 0)
            if item.product_id and item.exception_code == "UNLINKED_PRODUCT":
                item.exception_code = ""
            reconcile_state(
                item,
                ORDER_ITEM_STATES,
                desired_item_status,
                entity_type="order_item",
                metadata={
                    "order_id": int(order.id),
                    "platform": str(order.platform or ""),
                    "external_order_id": str(order.external_order_id or ""),
                    "external_item_id": str(item.external_item_id or ""),
                },
            )

        if legacy.platform in {"coupang", "smartstore"}:
            reason = "판매채널 주문 상태 확인 필요"
            ops = db.query(OSOrderOpsState).filter_by(order_item_id=item.id).first()
            if item_observation == "exception":
                if not ops:
                    ops = OSOrderOpsState(order_item_id=item.id)
                    db.add(ops)
                if not ops.shipment_hold:
                    ops.shipment_hold = True
                    ops.hold_reason = reason
            elif ops and ops.hold_reason == reason and not ops.claim_blocked:
                ops.shipment_hold = False
                ops.hold_reason = ""

        if os_product:
            supplier = (
                _supplier(db, legacy.supplier or "")
                if legacy.supplier and str(item.fulfillment_mode or "dropship") == "dropship"
                else None
            )
            offer = None
            if supplier:
                offer = db.query(OSSupplierOffer).filter_by(
                    supplier_id=supplier.id,
                    product_id=os_product.id,
                ).first()
                if offer:
                    item.supplier_offer_id = offer.id
                    if listing_variant:
                        listing_variant.active_supplier_offer_id = offer.id
            if legacy.supplier_order_id or legacy.tracking_number:
                desired_fulfillment_status = "shipped" if legacy.tracking_number else "ordered"
                fulfillment = db.query(OSFulfillment).filter_by(order_item_id=item.id).first()
                if not fulfillment:
                    fulfillment = OSFulfillment(
                        order_item_id=item.id,
                        supplier_offer_id=offer.id if offer else None,
                        supplier_code=legacy.supplier or "",
                        supplier_order_id=legacy.supplier_order_id or "",
                        fulfillment_mode=str(item.fulfillment_mode or "dropship"),
                        status=desired_fulfillment_status,
                        quantity=item.quantity,
                        delivery_company=legacy.delivery_company or "",
                        tracking_number=legacy.tracking_number or "",
                        invoice_registered=bool(legacy.invoice_registered),
                        ordered_at=legacy.fulfilled_at,
                        shipped_at=legacy.shipped_at,
                    )
                    db.add(fulfillment)
                    db.flush()
                    stage_workflow_event(
                        db,
                        tenant_id=int(order.tenant_id or 1),
                        workflow_event_type="fulfillment.collected",
                        aggregate_type="fulfillment",
                        aggregate_id=int(fulfillment.id),
                        facts={
                            "fulfillment_id": int(fulfillment.id),
                            "order_item_id": int(item.id),
                            "supplier_code": str(fulfillment.supplier_code or ""),
                            "supplier_order_id": str(fulfillment.supplier_order_id or ""),
                            "status": str(fulfillment.status or ""),
                            "tracking_number_present": bool(fulfillment.tracking_number),
                        },
                        event_key=f"workflow:fulfillment-collected:{int(fulfillment.id)}",
                    )
                else:
                    fulfillment.supplier_order_id = legacy.supplier_order_id or fulfillment.supplier_order_id
                    fulfillment.delivery_company = legacy.delivery_company or fulfillment.delivery_company
                    fulfillment.tracking_number = legacy.tracking_number or fulfillment.tracking_number
                    fulfillment.invoice_registered = bool(legacy.invoice_registered)
                    fulfillment.shipped_at = legacy.shipped_at or fulfillment.shipped_at
                    reconcile_state(
                        fulfillment,
                        FULFILLMENT_STATES,
                        desired_fulfillment_status,
                        entity_type="fulfillment",
                        metadata={
                            "order_item_id": int(item.id),
                            "supplier_code": str(fulfillment.supplier_code or ""),
                            "supplier_order_id": str(fulfillment.supplier_order_id or ""),
                        },
                    )
    return orders_changed, items_changed

def _sync_financials(db, product_map: dict[int, OSProduct]) -> int:
    changed = 0
    for legacy in db.query(Order).all():
        order = db.query(OSSalesOrder).filter_by(
            platform=legacy.platform,
            account_key="default",
            external_order_id=str(legacy.platform_order_id or ""),
        ).first()
        if not order:
            continue
        os_product = product_map.get(legacy.product_id)
        item_q = db.query(OSSalesOrderItem).filter_by(order_id=order.id)
        if os_product:
            item_q = item_q.filter(OSSalesOrderItem.product_id == os_product.id)
        item = item_q.order_by(OSSalesOrderItem.id.asc()).first()
        if not item:
            continue
        line = db.query(OSSettlementLine).filter_by(order_item_id=item.id).first()
        values = {
            "gross_revenue_krw": int(round(float(legacy.gross_revenue or 0))),
            "supply_cost_krw": int(round(float(legacy.supply_cost or 0))),
            "platform_fee_krw": int(round(float(legacy.platform_fee or 0))),
            "shipping_cost_krw": int(round(float(legacy.net_shipping_cost or 0))),
            "ad_cost_krw": int(round(float(legacy.ad_cost or 0))),
            "return_cost_krw": int(round(float(legacy.return_cost or 0))),
            "tax_cost_krw": int(round(float(legacy.vat_payable or 0))),
            "net_profit_krw": int(round(float(legacy.net_profit or 0))),
            "status": "settled" if legacy.settled_at else "provisional",
            "settled_at": legacy.settled_at,
        }
        if not line:
            # Compatibility seed only. Legacy financial columns are not an
            # append-only source of truth and may encode unknown as zero.
            # Therefore they may initialize an estimated summary, but they can
            # never overwrite an existing canonical ledger-backed line.
            line = OSSettlementLine(
                tenant_id=int(order.tenant_id or 1),
                order_item_id=item.id,
                platform=legacy.platform,
                settlement_stage="estimated",
                ad_cost_attribution_status="unattributed",
                is_finalized=False,
                **values,
            )
            db.add(line)
            changed += 1
    return changed


def _lock_legacy_bridge(db) -> None:
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(713402111)"))
    elif db.get_bind().dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))


def sync_legacy_orders_to_os() -> dict[str, Any]:
    """Commit marketplace orders independently of changes to the product catalog."""
    ensure_os_schema()
    with get_db() as db:
        _lock_legacy_bridge(db)
        rows = (
            db.query(Product.id, OSProduct, OSProductVariant)
            .join(OSProduct, (OSProduct.sku == Product.sku) & (OSProduct.tenant_id == DEFAULT_TENANT_ID))
            .outerjoin(OSProductVariant, (OSProductVariant.product_id == OSProduct.id)
                       & (OSProductVariant.option_key == "__default__"))
            .filter(Product.id.in_(db.query(PlatformOrder.product_id).filter(PlatformOrder.product_id.is_not(None))))
            .all()
        )
        product_map = {legacy_id: product for legacy_id, product, _ in rows}
        variant_map = {legacy_id: variant for legacy_id, _, variant in rows if variant}
        orders, items = _sync_orders(db, product_map, variant_map)
        db.commit()
        return {"ok": True, "new_orders": orders, "new_order_items": items}


def migrate_legacy_to_os() -> dict[str, Any]:
    """Reconcile all currently supported legacy operational data into v3."""
    ensure_os_schema()
    with get_db() as db:
        _lock_legacy_bridge(db)
        product_map, variant_map = _product_maps(db)
        offers = _sync_offers(db, product_map, variant_map)
        listings, _ = _sync_listings(db, product_map, variant_map)
        orders, order_items = _sync_orders(db, product_map, variant_map)
        settlements = _sync_financials(db, product_map)
        db.commit()
        return {
            "ok": True,
            "products": len(product_map),
            "variants": len(variant_map),
            "new_offers": offers,
            "new_listings": listings,
            "new_orders": orders,
            "new_order_items": order_items,
            "new_settlements": settlements,
            "synced_at": datetime.utcnow().isoformat(),
        }
