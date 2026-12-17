"""Manual supplier-offer verification with audit trail.

Only local Canonical DB state is changed. Marketplace/supplier external mutations
are never performed here.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.models import OSAuditEvent, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_mapping_read_model import _is_placeholder_supplier


def supplier_offer_verification_board(
    tenant_id: int,
    *,
    product_id: int,
) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    pid = int(product_id)

    with get_db() as db:
        product = (
            db.query(OSProduct)
            .filter(OSProduct.id == pid, OSProduct.tenant_id == tid)
            .first()
        )
        if not product:
            raise LookupError("상품을 찾을 수 없습니다.")

        rows = (
            db.query(OSSupplierOffer, OSSupplier, OSOfferVerification)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .outerjoin(OSOfferVerification, OSOfferVerification.offer_id == OSSupplierOffer.id)
            .filter(
                OSSupplierOffer.product_id == pid,
                OSSupplierOffer.status == "active",
            )
            .order_by(OSSupplier.code.asc(), OSSupplierOffer.id.asc())
            .all()
        )

        items: list[dict[str, Any]] = []
        for offer, supplier, verification in rows:
            code = str(supplier.code or "")
            if _is_placeholder_supplier(code):
                continue
            items.append({
                "offer_id": int(offer.id),
                "supplier_code": code,
                "supplier_name": str(supplier.name or code),
                "supplier_product_id": str(offer.supplier_product_id or ""),
                "supplier_variant_id": str(offer.supplier_variant_id or ""),
                "source_url": str(offer.source_url or ""),
                "supply_price_krw": int(offer.supply_price_krw) if offer.supply_price_krw is not None else None,
                "shipping_fee_krw": int(offer.shipping_fee_krw) if offer.shipping_fee_krw is not None else None,
                "stock_qty": int(offer.stock_qty) if offer.stock_qty is not None else None,
                "moq": int(offer.moq) if offer.moq is not None else None,
                "lead_time_days": int(offer.lead_time_days or 0),
                "verification": {
                    "price_known": bool(verification.price_known) if verification else False,
                    "shipping_fee_known": bool(verification.shipping_fee_known) if verification else False,
                    "stock_known": bool(verification.stock_known) if verification else False,
                    "moq_known": bool(verification.moq_known) if verification else False,
                    "variant_identity_verified": bool(verification.variant_identity_verified) if verification else False,
                    "online_sale_allowed_known": bool(verification.online_sale_allowed_known) if verification else False,
                    "online_sale_allowed": bool(verification.online_sale_allowed) if verification else False,
                    "authenticity_evidence_known": bool(verification.authenticity_evidence_known) if verification else False,
                    "authenticity_evidence_available": bool(verification.authenticity_evidence_available) if verification else False,
                    "verification_status": str(verification.verification_status or "unverified") if verification else "unverified",
                    "verification_source": str(verification.verification_source or "") if verification else "",
                    "note": str(verification.note or "") if verification else "",
                    "verified_at": verification.verified_at if verification else None,
                    "updated_at": verification.updated_at if verification else None,
                },
                "dropship_order_ready": bool(verification and verification.dropship_order_ready()),
            })

        return {
            "ok": True,
            "product": {
                "id": int(product.id),
                "sku": str(product.sku or ""),
                "name": str(product.name or ""),
            },
            "items": items,
            "count": len(items),
        }


def _validate_known_values(
    *,
    price_known: bool,
    supply_price_krw: int | None,
    shipping_fee_known: bool,
    shipping_fee_krw: int | None,
    stock_known: bool,
    stock_qty: int | None,
    moq_known: bool,
    moq: int | None,
) -> None:
    if price_known and (supply_price_krw is None or int(supply_price_krw) <= 0):
        raise ValueError("공급가를 검증 완료하려면 1원 이상의 실제 공급가가 필요합니다.")
    if shipping_fee_known and (shipping_fee_krw is None or int(shipping_fee_krw) < 0):
        raise ValueError("배송비를 검증 완료하려면 0원 이상의 실제 배송비가 필요합니다.")
    if stock_known and (stock_qty is None or int(stock_qty) < 0):
        raise ValueError("재고를 검증 완료하려면 0 이상의 실제 재고가 필요합니다.")
    if moq_known and (moq is None or int(moq) < 1):
        raise ValueError("MOQ를 검증 완료하려면 1 이상의 최소주문수량이 필요합니다.")


def update_supplier_offer_verification(
    *,
    tenant_id: int,
    product_id: int,
    offer_id: int,
    actor: str,
    supply_price_krw: int | None,
    shipping_fee_krw: int | None,
    stock_qty: int | None,
    moq: int | None,
    price_known: bool,
    shipping_fee_known: bool,
    stock_known: bool,
    moq_known: bool,
    variant_identity_verified: bool,
    online_sale_allowed_known: bool = False,
    online_sale_allowed: bool = False,
    authenticity_evidence_known: bool = False,
    authenticity_evidence_available: bool = False,
    verification_source: str = "operator:manual",
    note: str = "",
) -> dict[str, Any]:
    ensure_os_schema()
    tid = int(tenant_id)
    pid = int(product_id)
    oid = int(offer_id)

    _validate_known_values(
        price_known=price_known,
        supply_price_krw=supply_price_krw,
        shipping_fee_known=shipping_fee_known,
        shipping_fee_krw=shipping_fee_krw,
        stock_known=stock_known,
        stock_qty=stock_qty,
        moq_known=moq_known,
        moq=moq,
    )

    source = str(verification_source or "operator:manual").strip()[:80]
    note_text = str(note or "").strip()[:4000]
    actor_name = str(actor or "user").strip()[:120]

    with get_db() as db:
        product = (
            db.query(OSProduct)
            .filter(OSProduct.id == pid, OSProduct.tenant_id == tid)
            .first()
        )
        if not product:
            raise LookupError("상품을 찾을 수 없습니다.")

        row = (
            db.query(OSSupplierOffer, OSSupplier)
            .join(OSSupplier, OSSupplier.id == OSSupplierOffer.supplier_id)
            .filter(
                OSSupplierOffer.id == oid,
                OSSupplierOffer.product_id == pid,
            )
            .first()
        )
        if not row:
            raise LookupError("공급 Offer를 찾을 수 없습니다.")

        offer, supplier = row
        if _is_placeholder_supplier(str(supplier.code or "")):
            raise ValueError("판매채널 import placeholder는 공급정보 검증 대상으로 사용할 수 없습니다.")

        verification = (
            db.query(OSOfferVerification)
            .filter(OSOfferVerification.offer_id == oid)
            .first()
        )
        if verification is None:
            verification = OSOfferVerification(offer_id=oid)
            db.add(verification)
            db.flush()

        before = {
            "supply_price_krw": int(offer.supply_price_krw) if offer.supply_price_krw is not None else None,
            "shipping_fee_krw": int(offer.shipping_fee_krw) if offer.shipping_fee_krw is not None else None,
            "stock_qty": int(offer.stock_qty) if offer.stock_qty is not None else None,
            "moq": int(offer.moq) if offer.moq is not None else None,
            "price_known": bool(verification.price_known),
            "shipping_fee_known": bool(verification.shipping_fee_known),
            "stock_known": bool(verification.stock_known),
            "moq_known": bool(verification.moq_known),
            "variant_identity_verified": bool(verification.variant_identity_verified),
            "online_sale_allowed_known": bool(verification.online_sale_allowed_known),
            "online_sale_allowed": bool(verification.online_sale_allowed),
            "authenticity_evidence_known": bool(verification.authenticity_evidence_known),
            "authenticity_evidence_available": bool(verification.authenticity_evidence_available),
            "verification_status": str(verification.verification_status or "unverified"),
            "verification_source": str(verification.verification_source or ""),
            "note": str(verification.note or ""),
        }

        # Only explicitly verified commercial facts are promoted into Canonical
        # offer values. Inputs paired with known=False are ignored so an
        # unverified number cannot leak into pricing/inventory automation.
        offer.supply_price_krw = (
            int(supply_price_krw)
            if price_known and supply_price_krw is not None
            else None
        )
        offer.shipping_fee_krw = (
            int(shipping_fee_krw)
            if shipping_fee_known and shipping_fee_krw is not None
            else None
        )
        offer.stock_qty = (
            int(stock_qty)
            if stock_known and stock_qty is not None
            else None
        )
        offer.moq = (
            int(moq)
            if moq_known and moq is not None
            else None
        )

        verification.price_known = bool(price_known)
        verification.shipping_fee_known = bool(shipping_fee_known)
        verification.stock_known = bool(stock_known)
        verification.moq_known = bool(moq_known)
        verification.variant_identity_verified = bool(variant_identity_verified)
        verification.online_sale_allowed_known = bool(online_sale_allowed_known)
        verification.online_sale_allowed = (
            bool(online_sale_allowed)
            if verification.online_sale_allowed_known
            else False
        )
        verification.authenticity_evidence_known = bool(authenticity_evidence_known)
        verification.authenticity_evidence_available = (
            bool(authenticity_evidence_available)
            if verification.authenticity_evidence_known
            else False
        )
        verification.verification_status = (
            "verified"
            if all((
                verification.price_known,
                verification.shipping_fee_known,
                verification.stock_known,
                verification.moq_known,
                verification.variant_identity_verified,
                verification.online_sale_allowed_known,
                verification.online_sale_allowed,
                verification.authenticity_evidence_known,
                verification.authenticity_evidence_available,
            ))
            else "needs_review"
        )
        verification.verification_source = source
        verification.note = note_text
        verification.verified_at = (
            datetime.utcnow()
            if verification.verification_status == "verified"
            else None
        )

        after = {
            "supply_price_krw": int(offer.supply_price_krw) if offer.supply_price_krw is not None else None,
            "shipping_fee_krw": int(offer.shipping_fee_krw) if offer.shipping_fee_krw is not None else None,
            "stock_qty": int(offer.stock_qty) if offer.stock_qty is not None else None,
            "moq": int(offer.moq) if offer.moq is not None else None,
            "price_known": bool(verification.price_known),
            "shipping_fee_known": bool(verification.shipping_fee_known),
            "stock_known": bool(verification.stock_known),
            "moq_known": bool(verification.moq_known),
            "variant_identity_verified": bool(verification.variant_identity_verified),
            "online_sale_allowed_known": bool(verification.online_sale_allowed_known),
            "online_sale_allowed": bool(verification.online_sale_allowed),
            "authenticity_evidence_known": bool(verification.authenticity_evidence_known),
            "authenticity_evidence_available": bool(verification.authenticity_evidence_available),
            "verification_status": str(verification.verification_status or "unverified"),
            "verification_source": str(verification.verification_source or ""),
            "note": str(verification.note or ""),
        }

        ready = bool(verification.dropship_order_ready())

        db.add(OSAuditEvent(
            tenant_id=tid,
            actor=actor_name,
            action="supplier_offer.verification.update",
            entity_type="supplier_offer",
            entity_id=str(oid),
            data_json=json.dumps({
                "product_id": pid,
                "supplier_code": str(supplier.code or ""),
                "supplier_product_id": str(offer.supplier_product_id or ""),
                "before": before,
                "after": after,
                "dropship_order_ready": ready,
                "marketplace_mutations_performed": 0,
                "supplier_mutations_performed": 0,
            }, ensure_ascii=False, default=str),
        ))
        db.commit()

        return {
            "ok": True,
            "product_id": pid,
            "offer_id": oid,
            "supplier_code": str(supplier.code or ""),
            "supplier_product_id": str(offer.supplier_product_id or ""),
            "dropship_order_ready": ready,
            "verification": after,
            "marketplace_mutations_performed": 0,
            "supplier_mutations_performed": 0,
        }
