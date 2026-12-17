"""Canonical fulfillment-mode services.

Dropship orders keep the verified SupplierOffer -> Approval -> dangerous worker
flow. Non-dropship orders use an internal fulfillment work record and never
invent a supplier order. Cost/stock truth remains explicit via *_known flags.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.domain_events import stage_workflow_event
from app.os.models import (
    OSFulfillment,
    OSListingVariant,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
)
from app.os.schema import ensure_os_schema
from app.os.state import (
    FULFILLMENT_STATES,
    ORDER_ITEM_STATES,
    ORDER_STATES,
    transition_to_reachable_status,
)


FULFILLMENT_MODES = {"dropship", "stocked", "made_to_order", "oem", "manual"}


def normalize_fulfillment_mode(value: str | None) -> str:
    mode = str(value or "dropship").strip().lower()
    if mode not in FULFILLMENT_MODES:
        raise ValueError(f"unsupported fulfillment_mode: {value}")
    return mode


def is_dropship_mode(value: str | None) -> bool:
    return normalize_fulfillment_mode(value) == "dropship"


def _resolve_variant(
    db,
    *,
    item: OSSalesOrderItem | None = None,
    product_id: int,
    variant_id: int | None = None,
) -> OSProductVariant | None:
    resolved_variant_id = int(variant_id or (item.variant_id if item else 0) or 0)
    if not resolved_variant_id and item and item.listing_variant_id:
        listing_variant = db.get(OSListingVariant, int(item.listing_variant_id))
        if listing_variant and listing_variant.variant_id:
            resolved_variant_id = int(listing_variant.variant_id)

    if resolved_variant_id:
        return db.query(OSProductVariant).filter(
            OSProductVariant.id == resolved_variant_id,
            OSProductVariant.product_id == int(product_id),
        ).first()

    rows = db.query(OSProductVariant).filter(
        OSProductVariant.product_id == int(product_id),
        OSProductVariant.status == "active",
    ).order_by(OSProductVariant.id.asc()).all()
    return rows[0] if len(rows) == 1 else None


def fulfillment_profile(
    *,
    tenant_id: int,
    product_id: int,
    variant_id: int | None = None,
) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        product = db.query(OSProduct).filter(
            OSProduct.id == int(product_id),
            OSProduct.tenant_id == int(tenant_id),
        ).first()
        if product is None:
            raise LookupError("상품을 찾을 수 없습니다.")
        variant = _resolve_variant(
            db,
            product_id=int(product.id),
            variant_id=variant_id,
        )
        return {
            "product_id": int(product.id),
            "variant_id": int(variant.id) if variant else None,
            "fulfillment_mode": normalize_fulfillment_mode(product.fulfillment_mode),
            "unit_cost_krw": (
                int(variant.fulfillment_unit_cost_krw)
                if variant and variant.fulfillment_unit_cost_krw is not None
                else None
            ),
            "shipping_cost_krw": (
                int(variant.fulfillment_shipping_cost_krw)
                if variant and variant.fulfillment_shipping_cost_krw is not None
                else None
            ),
            "stock_qty": (
                int(variant.fulfillment_stock_qty)
                if variant and variant.fulfillment_stock_qty is not None
                else None
            ),
            "reserved_qty": int(variant.fulfillment_reserved_qty or 0) if variant else 0,
            "unit_cost_known": bool(variant and variant.fulfillment_unit_cost_known),
            "shipping_cost_known": bool(variant and variant.fulfillment_shipping_cost_known),
            "stock_known": bool(variant and variant.fulfillment_stock_known),
            "lead_time_days": int(variant.fulfillment_lead_time_days or 0) if variant else 0,
        }


def update_fulfillment_profile(
    *,
    tenant_id: int,
    product_id: int,
    fulfillment_mode: str,
    variant_id: int | None = None,
    unit_cost_krw: int | None = None,
    shipping_cost_krw: int | None = None,
    stock_qty: int | None = None,
    unit_cost_known: bool = False,
    shipping_cost_known: bool = False,
    stock_known: bool = False,
    lead_time_days: int = 0,
) -> dict[str, Any]:
    """Update canonical non-dropship truth without turning unknown into zero."""
    ensure_os_schema()
    mode = normalize_fulfillment_mode(fulfillment_mode)
    if unit_cost_known and unit_cost_krw is None:
        raise ValueError("unit_cost_known=true이면 unit_cost_krw가 필요합니다.")
    if shipping_cost_known and shipping_cost_krw is None:
        raise ValueError("shipping_cost_known=true이면 shipping_cost_krw가 필요합니다.")
    if stock_known and stock_qty is None:
        raise ValueError("stock_known=true이면 stock_qty가 필요합니다.")
    if unit_cost_krw is not None and int(unit_cost_krw) < 0:
        raise ValueError("unit_cost_krw는 0 이상이어야 합니다.")
    if shipping_cost_krw is not None and int(shipping_cost_krw) < 0:
        raise ValueError("shipping_cost_krw는 0 이상이어야 합니다.")
    if stock_qty is not None and int(stock_qty) < 0:
        raise ValueError("stock_qty는 0 이상이어야 합니다.")

    with get_db() as db:
        product = db.query(OSProduct).filter(
            OSProduct.id == int(product_id),
            OSProduct.tenant_id == int(tenant_id),
        ).first()
        if product is None:
            raise LookupError("상품을 찾을 수 없습니다.")
        variant = _resolve_variant(
            db,
            product_id=int(product.id),
            variant_id=variant_id,
        )
        if variant is None:
            raise ValueError("옵션이 여러 개인 상품은 variant_id를 지정해야 합니다.")

        product.fulfillment_mode = mode
        # Keep the legacy classification compatible for the two historical modes.
        if mode in {"dropship", "stocked"}:
            product.product_type = mode

        variant.fulfillment_unit_cost_known = bool(unit_cost_known)
        variant.fulfillment_shipping_cost_known = bool(shipping_cost_known)
        variant.fulfillment_stock_known = bool(stock_known)
        variant.fulfillment_unit_cost_krw = int(unit_cost_krw) if unit_cost_known else None
        variant.fulfillment_shipping_cost_krw = (
            int(shipping_cost_krw) if shipping_cost_known else None
        )
        variant.fulfillment_stock_qty = int(stock_qty) if stock_known else None
        variant.fulfillment_lead_time_days = max(0, int(lead_time_days or 0))
        if variant.fulfillment_stock_qty is not None:
            variant.fulfillment_reserved_qty = min(
                int(variant.fulfillment_reserved_qty or 0),
                int(variant.fulfillment_stock_qty),
            )

        db.commit()
        return {
            "ok": True,
            **fulfillment_profile(
                tenant_id=int(tenant_id),
                product_id=int(product_id),
                variant_id=int(variant.id),
            ),
        }


def _set_item_exception(item: OSSalesOrderItem, code: str) -> None:
    item.status = "exception"
    item.exception_code = str(code or "")[:80]


def prepare_internal_fulfillment(
    order_item_id: int,
    *,
    tenant_id: int = 1,
    actor: str = "system",
) -> dict[str, Any]:
    """Create a non-dropship work item without any supplier order."""
    ensure_os_schema()
    with get_db() as db:
        item = db.get(OSSalesOrderItem, int(order_item_id))
        if item is None:
            return {"ok": False, "code": "ORDER_ITEM_MISSING", "error": "주문 품목을 찾을 수 없습니다."}
        order = db.get(OSSalesOrder, int(item.order_id))
        if order is None or int(order.tenant_id) != int(tenant_id):
            return {"ok": False, "code": "ORDER_MISSING", "error": "주문을 찾을 수 없습니다."}
        if not item.product_id:
            _set_item_exception(item, "UNLINKED_PRODUCT")
            db.commit()
            return {"ok": False, "code": "UNLINKED_PRODUCT", "error": "내부 상품과 연결되지 않은 주문입니다."}

        product = db.query(OSProduct).filter(
            OSProduct.id == int(item.product_id),
            OSProduct.tenant_id == int(tenant_id),
        ).first()
        if product is None:
            _set_item_exception(item, "UNLINKED_PRODUCT")
            db.commit()
            return {"ok": False, "code": "UNLINKED_PRODUCT", "error": "내부 상품을 찾을 수 없습니다."}

        mode = normalize_fulfillment_mode(item.fulfillment_mode or product.fulfillment_mode)
        item.fulfillment_mode = mode
        if mode == "dropship":
            return {"ok": False, "code": "DROPSHIP_MODE", "error": "위탁 상품은 공급처 발주 경로를 사용해야 합니다."}

        if item.status in {"shipped", "completed", "cancelled"}:
            existing = db.query(OSFulfillment).filter_by(order_item_id=int(item.id)).first()
            return {
                "ok": True,
                "already_prepared": True,
                "fulfillment_id": int(existing.id) if existing else None,
                "fulfillment_mode": mode,
                "requires_supplier_order": False,
            }

        variant = _resolve_variant(db, item=item, product_id=int(product.id))
        if variant is None:
            _set_item_exception(item, "INTERNAL_VARIANT_REQUIRED")
            db.commit()
            return {
                "ok": False,
                "code": "INTERNAL_VARIANT_REQUIRED",
                "error": "비위탁 상품 옵션을 하나로 확정할 수 없습니다.",
            }
        item.variant_id = int(variant.id)

        quantity = max(1, int(item.quantity or 1))
        if mode == "stocked":
            if not bool(variant.fulfillment_stock_known) or variant.fulfillment_stock_qty is None:
                _set_item_exception(item, "INTERNAL_STOCK_UNKNOWN")
                db.commit()
                return {
                    "ok": False,
                    "code": "INTERNAL_STOCK_UNKNOWN",
                    "error": "자체재고 수량이 확인되지 않았습니다.",
                }
            available = (
                int(variant.fulfillment_stock_qty)
                - int(variant.fulfillment_reserved_qty or 0)
            )
            if available < quantity:
                _set_item_exception(item, "INTERNAL_STOCK_SHORTAGE")
                db.commit()
                return {
                    "ok": False,
                    "code": "INTERNAL_STOCK_SHORTAGE",
                    "error": f"가용 자체재고가 부족합니다: {available} < {quantity}",
                }

        fulfillment = db.query(OSFulfillment).filter_by(order_item_id=int(item.id)).first()
        if fulfillment and fulfillment.status in {"ordered", "shipping", "shipped", "completed"}:
            return {
                "ok": True,
                "already_prepared": True,
                "fulfillment_id": int(fulfillment.id),
                "fulfillment_mode": mode,
                "requires_supplier_order": False,
            }

        unit_cost_known = bool(variant.fulfillment_unit_cost_known)
        shipping_known = bool(variant.fulfillment_shipping_cost_known)
        unit_cost = (
            int(variant.fulfillment_unit_cost_krw)
            if unit_cost_known and variant.fulfillment_unit_cost_krw is not None
            else 0
        )
        shipping_cost = (
            int(variant.fulfillment_shipping_cost_krw)
            if shipping_known and variant.fulfillment_shipping_cost_krw is not None
            else 0
        )

        if fulfillment is None:
            reserved = quantity if mode == "stocked" else 0
            if reserved:
                variant.fulfillment_reserved_qty = int(variant.fulfillment_reserved_qty or 0) + reserved
            fulfillment = OSFulfillment(
                order_item_id=int(item.id),
                supplier_offer_id=None,
                supplier_code="",
                supplier_order_id="",
                fulfillment_mode=mode,
                status="ordered",
                quantity=quantity,
                supply_cost_krw=unit_cost * quantity,
                shipping_cost_krw=shipping_cost,
                supply_cost_known=unit_cost_known,
                shipping_cost_known=shipping_known,
                inventory_reserved_qty=reserved,
                inventory_committed=False,
                ordered_at=datetime.utcnow(),
            )
            db.add(fulfillment)
            db.flush()
        else:
            fulfillment.fulfillment_mode = mode
            fulfillment.supplier_offer_id = None
            fulfillment.supplier_code = ""
            fulfillment.supplier_order_id = ""
            fulfillment.quantity = quantity
            fulfillment.supply_cost_krw = unit_cost * quantity
            fulfillment.shipping_cost_krw = shipping_cost
            fulfillment.supply_cost_known = unit_cost_known
            fulfillment.shipping_cost_known = shipping_known
            if fulfillment.status == "failed":
                transition_to_reachable_status(
                    db,
                    fulfillment,
                    FULFILLMENT_STATES,
                    "ordered",
                    entity_type="fulfillment",
                    actor=actor,
                    reason="retry internal fulfillment",
                    metadata={"fulfillment_mode": mode},
                )

        if item.status not in {"ordered", "shipped", "completed", "cancelled"}:
            transition_to_reachable_status(
                db,
                item,
                ORDER_ITEM_STATES,
                "ordered",
                entity_type="order_item",
                actor=actor,
                reason="internal fulfillment work prepared",
                metadata={"fulfillment_mode": mode, "fulfillment_id": int(fulfillment.id)},
            )
            item.exception_code = ""

        if order.status not in {"fulfilling", "shipped", "completed", "cancelled"}:
            transition_to_reachable_status(
                db,
                order,
                ORDER_STATES,
                "fulfilling",
                entity_type="order",
                actor=actor,
                reason="internal fulfillment work prepared",
                metadata={"fulfillment_mode": mode, "order_item_id": int(item.id)},
            )

        stage_workflow_event(
            db,
            tenant_id=int(tenant_id),
            workflow_event_type="fulfillment.internal.prepared",
            aggregate_type="fulfillment",
            aggregate_id=int(fulfillment.id),
            facts={
                "fulfillment_id": int(fulfillment.id),
                "order_item_id": int(item.id),
                "product_id": int(product.id),
                "variant_id": int(variant.id),
                "fulfillment_mode": mode,
                "supply_cost_known": unit_cost_known,
                "shipping_cost_known": shipping_known,
                "inventory_reserved_qty": int(fulfillment.inventory_reserved_qty or 0),
            },
            event_key=f"workflow:internal-fulfillment-prepared:{int(fulfillment.id)}",
        )
        db.commit()
        return {
            "ok": True,
            "fulfillment_id": int(fulfillment.id),
            "order_item_id": int(item.id),
            "fulfillment_mode": mode,
            "requires_supplier_order": False,
            "status": str(fulfillment.status),
            "supply_cost_known": unit_cost_known,
            "shipping_cost_known": shipping_known,
            "inventory_reserved_qty": int(fulfillment.inventory_reserved_qty or 0),
        }


def release_cancelled_internal_reservations(*, tenant_id: int = 1) -> dict[str, int]:
    """Release stocked reservations for cancelled work that never shipped."""
    ensure_os_schema()
    released = 0
    with get_db() as db:
        rows = (
            db.query(OSFulfillment, OSSalesOrderItem, OSSalesOrder)
            .join(OSSalesOrderItem, OSSalesOrderItem.id == OSFulfillment.order_item_id)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSalesOrder.tenant_id == int(tenant_id),
                OSFulfillment.fulfillment_mode == "stocked",
                OSFulfillment.inventory_committed.is_(False),
                OSFulfillment.inventory_reserved_qty > 0,
            )
            .all()
        )
        for fulfillment, item, _ in rows:
            if item.status != "cancelled" and fulfillment.status != "cancelled":
                continue
            variant = db.get(OSProductVariant, int(item.variant_id or 0)) if item.variant_id else None
            reserved = int(fulfillment.inventory_reserved_qty or 0)
            if variant is not None:
                variant.fulfillment_reserved_qty = max(
                    0,
                    int(variant.fulfillment_reserved_qty or 0) - reserved,
                )
            fulfillment.inventory_reserved_qty = 0
            released += reserved
        db.commit()
    return {"released_qty": released}
