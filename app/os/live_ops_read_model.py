"""Tenant-safe operational read models for Commerce OS v4."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func

from app.db import get_db
from app.os.commerce_automation_models import OSInventoryAutomationState
from app.os.commerce_ops_models import OSInventoryPolicy
from app.os.models import (
    OSFulfillment,
    OSListing,
    OSProduct,
    OSSettlementLine,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplierOffer,
)
from app.os.schema import ensure_os_schema


_FALLBACK_FEE_RATE = {
    "coupang": 0.105,
    "smartstore": 0.06,
}
_TARGET_MARGIN_RATE = 0.36


def fulfillment_board(tenant_id: int, *, limit: int = 300) -> dict[str, Any]:
    """Return the order-item -> supplier-order -> tracking pipeline for one tenant."""
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        rows = (
            db.query(OSSalesOrderItem, OSSalesOrder, OSFulfillment)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .outerjoin(OSFulfillment, OSFulfillment.order_item_id == OSSalesOrderItem.id)
            .filter(OSSalesOrder.tenant_id == tid)
            .order_by(OSSalesOrderItem.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )

        metrics = {
            "total": len(rows),
            "approval_wait": 0,
            "ordering": 0,
            "ordered": 0,
            "tracking_wait": 0,
            "shipped": 0,
            "exceptions": 0,
        }
        items: list[dict[str, Any]] = []

        for item, order, fulfillment in rows:
            fulfillment_status = str(fulfillment.status or "") if fulfillment else ""
            error = str(item.exception_code or "")
            if fulfillment and (fulfillment.failure_code or fulfillment.failure_message):
                error = str(fulfillment.failure_message or fulfillment.failure_code)

            if fulfillment_status == "pending_approval":
                metrics["approval_wait"] += 1
            if fulfillment_status in {"approved", "ordering"}:
                metrics["ordering"] += 1
            if fulfillment_status in {"ordered", "shipping", "shipped", "completed"}:
                metrics["ordered"] += 1
            if fulfillment and fulfillment.supplier_order_id and not fulfillment.invoice_registered:
                metrics["tracking_wait"] += 1
            if fulfillment and fulfillment.invoice_registered:
                metrics["shipped"] += 1
            if error or item.status == "exception" or fulfillment_status == "failed":
                metrics["exceptions"] += 1

            quantity = max(1, int(item.quantity or 1))
            sale_amount = int(item.unit_sale_price_krw or 0) * quantity
            cost_amount = 0
            if fulfillment:
                cost_amount = int(fulfillment.supply_cost_krw or 0) + int(
                    fulfillment.shipping_cost_krw or 0
                )

            items.append({
                "order_item_id": int(item.id),
                "order_id": int(order.id),
                "platform": str(order.platform or ""),
                "external_order_id": str(order.external_order_id or ""),
                "external_item_id": str(item.external_item_id or ""),
                "product_name": str(item.product_name or ""),
                "quantity": quantity,
                "sale_amount_krw": sale_amount,
                "item_status": str(item.status or ""),
                "fulfillment_id": int(fulfillment.id) if fulfillment else None,
                "fulfillment_status": fulfillment_status,
                "supplier_code": str(fulfillment.supplier_code or "") if fulfillment else "",
                "supplier_order_id": str(fulfillment.supplier_order_id or "") if fulfillment else "",
                "cost_amount_krw": cost_amount,
                "delivery_company": str(fulfillment.delivery_company or "") if fulfillment else "",
                "tracking_number": str(fulfillment.tracking_number or "") if fulfillment else "",
                "invoice_registered": bool(fulfillment.invoice_registered) if fulfillment else False,
                "error": error,
                "ordered_at": order.ordered_at,
            })

        return {"metrics": metrics, "items": items}


def _best_offer(db, product_id: int) -> OSSupplierOffer | None:
    """Choose the cheapest active, positive-price offer without inventing stock."""
    return (
        db.query(OSSupplierOffer)
        .filter(
            OSSupplierOffer.product_id == int(product_id),
            OSSupplierOffer.status == "active",
            OSSupplierOffer.supply_price_krw > 0,
        )
        .order_by(
            OSSupplierOffer.supply_price_krw.asc(),
            OSSupplierOffer.shipping_fee_krw.asc(),
            OSSupplierOffer.id.asc(),
        )
        .first()
    )


def pricing_board(
    tenant_id: int,
    *,
    limit: int = 300,
    product_ids: list[int] | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Tenant-safe price/margin intelligence based on canonical OS records.

    Marketplace fee is deliberately marked as an estimate until tenant-specific
    fee policies are moved into the v4 tenant schema.
    """
    ensure_os_schema()
    tid = int(tenant_id)
    with get_db() as db:
        query = (
            db.query(OSListing, OSProduct)
            .join(OSProduct, OSProduct.id == OSListing.product_id)
            .filter(
                OSListing.tenant_id == tid,
                OSProduct.tenant_id == tid,
                OSListing.status.in_(["active", "paused", "failed", "pending_approval"]),
            )
        )
        selected_product_ids = sorted({
            int(value) for value in (product_ids or [])
            if int(value) > 0
        })
        if selected_product_ids:
            query = query.filter(OSListing.product_id.in_(selected_product_ids))

        row_limit = 2000 if selected_product_ids else 500
        rows = (
            query
            .order_by(OSListing.updated_at.desc(), OSListing.id.desc())
            .limit(max(1, min(int(limit), row_limit)))
            .all()
        )

        items: list[dict[str, Any]] = []
        metrics = {
            "listings": len(rows),
            "profitable": 0,
            "below_target": 0,
            "cost_unknown": 0,
            "negative_margin": 0,
        }

        for listing, product in rows:
            offer = _best_offer(db, int(product.id))
            sale_price = max(0, int(listing.sale_price_krw or 0))
            supply_price = int(offer.supply_price_krw or 0) if offer else 0
            supplier_shipping = int(offer.shipping_fee_krw or 0) if offer else 0
            fee_rate = float(_FALLBACK_FEE_RATE.get(str(listing.platform or "").lower(), 0.10))
            fee_amount = int(round(sale_price * fee_rate)) if sale_price > 0 else 0
            contribution = sale_price - supply_price - supplier_shipping - fee_amount
            margin_rate = (contribution / sale_price) if sale_price > 0 and supply_price > 0 else 0.0

            if supply_price <= 0:
                risk = "COST_UNKNOWN"
                metrics["cost_unknown"] += 1
            elif contribution < 0:
                risk = "NEGATIVE"
                metrics["negative_margin"] += 1
            elif margin_rate < _TARGET_MARGIN_RATE:
                risk = "BELOW_TARGET"
                metrics["below_target"] += 1
            else:
                risk = "OK"
                metrics["profitable"] += 1

            target_price = 0
            denominator = 1.0 - fee_rate - _TARGET_MARGIN_RATE
            if supply_price > 0 and denominator > 0.01:
                target_price = int(
                    ((supply_price + supplier_shipping) / denominator + 9) // 10 * 10
                )

            items.append({
                "listing_id": int(listing.id),
                "product_id": int(product.id),
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "platform": str(listing.platform or ""),
                "listing_status": str(listing.status or ""),
                "external_product_id": str(listing.external_product_id or ""),
                "sale_price_krw": sale_price,
                "supply_price_krw": supply_price,
                "supplier_shipping_krw": supplier_shipping,
                "estimated_fee_rate": fee_rate,
                "estimated_fee_krw": fee_amount,
                "estimated_contribution_krw": contribution if supply_price > 0 else 0,
                "estimated_margin_rate": margin_rate,
                "target_margin_rate": _TARGET_MARGIN_RATE,
                "recommended_price_krw": target_price,
                "risk": risk,
                "supplier_stock_qty": int(offer.stock_qty) if offer and offer.stock_qty is not None else None,
                "offer_last_synced_at": offer.last_synced_at if offer else None,
                "listing_updated_at": listing.updated_at,
                "estimation_note": "판매채널 수수료는 tenant별 실제 카테고리 수수료가 연결되기 전 fallback 추정치입니다.",
            })

        return {
            "metrics": metrics,
            "policy": {
                "target_margin_rate": _TARGET_MARGIN_RATE,
                "fallback_fee_rate": dict(_FALLBACK_FEE_RATE),
                "fee_estimated": True,
            },
            "items": items,
        }



def inventory_board(tenant_id: int, *, limit: int = 300) -> dict[str, Any]:
    """Return tenant-safe supplier stock and automation state per master product."""
    ensure_os_schema()
    tid = int(tenant_id)
    stale_before = datetime.utcnow() - timedelta(hours=72)

    with get_db() as db:
        products = (
            db.query(OSProduct)
            .filter(
                OSProduct.tenant_id == tid,
                OSProduct.status != "archived",
            )
            .order_by(OSProduct.updated_at.desc(), OSProduct.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )

        metrics = {
            "products": len(products),
            "known_stock": 0,
            "unknown_stock": 0,
            "low_stock": 0,
            "sold_out": 0,
            "stale": 0,
            "auto_sold_out": 0,
        }
        items: list[dict[str, Any]] = []

        for product in products:
            offers = (
                db.query(OSSupplierOffer)
                .filter(
                    OSSupplierOffer.product_id == int(product.id),
                    OSSupplierOffer.status == "active",
                )
                .order_by(OSSupplierOffer.supply_price_krw.asc(), OSSupplierOffer.id.asc())
                .all()
            )
            policy = db.query(OSInventoryPolicy).filter_by(product_id=int(product.id)).first()
            state = db.query(OSInventoryAutomationState).filter_by(product_id=int(product.id)).first()
            listings = db.query(OSListing).filter(
                OSListing.tenant_id == tid,
                OSListing.product_id == int(product.id),
                OSListing.status.in_(["active", "paused"]),
            ).all()

            known_stocks = [int(x.stock_qty) for x in offers if x.stock_qty is not None]
            observed_stock = max(known_stocks) if known_stocks else None
            latest_sync = max(
                (x.last_synced_at for x in offers if x.last_synced_at is not None),
                default=None,
            )
            safety_stock = int(policy.safety_stock or 0) if policy else 0
            reserved_qty = int(policy.reserved_qty or 0) if policy else 0
            threshold = safety_stock + reserved_qty
            is_stale = bool(latest_sync is None or latest_sync < stale_before)

            if observed_stock is None:
                risk = "UNKNOWN"
                metrics["unknown_stock"] += 1
            elif observed_stock <= 0:
                risk = "SOLD_OUT"
                metrics["known_stock"] += 1
                metrics["sold_out"] += 1
            elif observed_stock <= threshold:
                risk = "LOW"
                metrics["known_stock"] += 1
                metrics["low_stock"] += 1
            elif is_stale:
                risk = "STALE"
                metrics["known_stock"] += 1
                metrics["stale"] += 1
            else:
                risk = "OK"
                metrics["known_stock"] += 1

            auto_sold_out = bool(state.auto_sold_out) if state else False
            if auto_sold_out:
                metrics["auto_sold_out"] += 1

            best_offer = next((x for x in offers if int(x.supply_price_krw or 0) > 0), None)
            items.append({
                "product_id": int(product.id),
                "sku": str(product.sku or ""),
                "product_name": str(product.name or ""),
                "product_status": str(product.status or ""),
                "product_type": str(product.product_type or ""),
                "observed_stock": observed_stock,
                "safety_stock": safety_stock,
                "reserved_qty": reserved_qty,
                "sellable_stock": (
                    max(0, observed_stock - reserved_qty)
                    if observed_stock is not None
                    else None
                ),
                "offer_count": len(offers),
                "best_supply_price_krw": int(best_offer.supply_price_krw or 0) if best_offer else 0,
                "best_shipping_fee_krw": int(best_offer.shipping_fee_krw or 0) if best_offer else 0,
                "active_listing_count": sum(1 for x in listings if x.status == "active"),
                "paused_listing_count": sum(1 for x in listings if x.status == "paused"),
                "auto_soldout_enabled": bool(policy.auto_soldout) if policy else False,
                "sellable": bool(policy.sellable) if policy else True,
                "auto_sold_out": auto_sold_out,
                "low_stock_confirmations": int(state.low_stock_confirmations or 0) if state else 0,
                "restock_confirmations": int(state.restock_confirmations or 0) if state else 0,
                "last_action": str(state.last_action or "") if state else "",
                "last_error": str(state.last_error or "") if state else "",
                "last_checked_at": state.last_checked_at if state else None,
                "offer_last_synced_at": latest_sync,
                "risk": risk,
            })

        return {
            "metrics": metrics,
            "freshness_hours": 72,
            "items": items,
        }


def settlement_board(tenant_id: int, *, limit: int = 300) -> dict[str, Any]:
    """Return the canonical tenant P&L ledger and exact accumulated costs."""
    ensure_os_schema()
    tid = int(tenant_id)

    with get_db() as db:
        rows = (
            db.query(OSSettlementLine, OSSalesOrderItem, OSSalesOrder)
            .join(OSSalesOrderItem, OSSalesOrderItem.id == OSSettlementLine.order_item_id)
            .join(OSSalesOrder, OSSalesOrder.id == OSSalesOrderItem.order_id)
            .filter(
                OSSettlementLine.tenant_id == tid,
                OSSalesOrder.tenant_id == tid,
            )
            .order_by(OSSettlementLine.updated_at.desc(), OSSettlementLine.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )

        totals = {
            "lines": len(rows),
            "gross_revenue_krw": 0,
            "supply_cost_krw": 0,
            "platform_fee_krw": 0,
            "shipping_cost_krw": 0,
            "ad_cost_krw": 0,
            "return_cost_krw": 0,
            "tax_cost_krw": 0,
            "net_profit_krw": 0,
            "settled_lines": 0,
            "provisional_lines": 0,
        }
        items: list[dict[str, Any]] = []

        for line, item, order in rows:
            gross = int(line.gross_revenue_krw or 0)
            supply = int(line.supply_cost_krw or 0)
            fee = int(line.platform_fee_krw or 0)
            shipping = int(line.shipping_cost_krw or 0)
            ad = int(line.ad_cost_krw or 0)
            returns = int(line.return_cost_krw or 0)
            tax = int(line.tax_cost_krw or 0)
            profit = int(line.net_profit_krw or 0)
            margin_rate = (profit / gross) if gross > 0 else 0.0

            totals["gross_revenue_krw"] += gross
            totals["supply_cost_krw"] += supply
            totals["platform_fee_krw"] += fee
            totals["shipping_cost_krw"] += shipping
            totals["ad_cost_krw"] += ad
            totals["return_cost_krw"] += returns
            totals["tax_cost_krw"] += tax
            totals["net_profit_krw"] += profit
            if line.status == "settled":
                totals["settled_lines"] += 1
            else:
                totals["provisional_lines"] += 1

            items.append({
                "settlement_line_id": int(line.id),
                "order_item_id": int(item.id),
                "platform": str(line.platform or order.platform or ""),
                "external_order_id": str(order.external_order_id or ""),
                "external_item_id": str(item.external_item_id or ""),
                "product_name": str(item.product_name or ""),
                "quantity": max(1, int(item.quantity or 1)),
                "status": str(line.status or ""),
                "gross_revenue_krw": gross,
                "supply_cost_krw": supply,
                "platform_fee_krw": fee,
                "shipping_cost_krw": shipping,
                "ad_cost_krw": ad,
                "return_cost_krw": returns,
                "tax_cost_krw": tax,
                "net_profit_krw": profit,
                "margin_rate": margin_rate,
                "settled_at": line.settled_at,
                "updated_at": line.updated_at,
            })

        gross_total = int(totals["gross_revenue_krw"])
        totals["margin_rate"] = (
            int(totals["net_profit_krw"]) / gross_total
            if gross_total > 0
            else 0.0
        )
        totals["total_cost_krw"] = (
            int(totals["supply_cost_krw"])
            + int(totals["platform_fee_krw"])
            + int(totals["shipping_cost_krw"])
            + int(totals["ad_cost_krw"])
            + int(totals["return_cost_krw"])
            + int(totals["tax_cost_krw"])
        )

        return {"metrics": totals, "items": items}
