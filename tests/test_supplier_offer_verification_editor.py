from __future__ import annotations

import json
from uuid import uuid4

import pytest

from app.db import get_db
from app.os.models import OSAuditEvent, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_verification_service import (
    supplier_offer_verification_board,
    update_supplier_offer_verification,
)


def _fixture_rows():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"VERIFY-{token}",
            name="검증 편집기 테스트 상품",
            brand="",
            category="",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        real_supplier = OSSupplier(
            code=f"ownerclan_verify_{token[:8]}",
            name="오너클랜 테스트",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        placeholder_supplier = OSSupplier(
            code=f"coupang_import_{token[:8]}",
            name="쿠팡 import",
            enabled=False,
            capabilities_json="[]",
            connection_status="unknown",
        )
        db.add_all([product, real_supplier, placeholder_supplier])
        db.flush()

        real_offer = OSSupplierOffer(
            supplier_id=int(real_supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"REAL-{token}",
            supplier_variant_id="",
            source_url="https://example.test/real",
            supply_price_krw=10000,
            shipping_fee_krw=0,
            stock_qty=None,
            moq=1,
            status="active",
            raw_json="{}",
        )
        placeholder_offer = OSSupplierOffer(
            supplier_id=int(placeholder_supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"IMPORT-{token}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=None,
            shipping_fee_krw=None,
            stock_qty=None,
            moq=None,
            status="active",
            raw_json="{}",
        )
        db.add_all([real_offer, placeholder_offer])
        db.flush()

        verification = OSOfferVerification(
            offer_id=int(real_offer.id),
            price_known=True,
            shipping_fee_known=False,
            stock_known=False,
            moq_known=False,
            variant_identity_verified=False,
            online_sale_allowed=False,
            authenticity_evidence_available=False,
            verification_source="ownerclan:live-detail",
            note="",
        )
        db.add(verification)
        db.commit()

        return {
            "product_id": int(product.id),
            "real_supplier_id": int(real_supplier.id),
            "placeholder_supplier_id": int(placeholder_supplier.id),
            "real_offer_id": int(real_offer.id),
            "placeholder_offer_id": int(placeholder_offer.id),
            "verification_id": int(verification.id),
            "token": token,
        }


def _cleanup(ids):
    with get_db() as db:
        audits = (
            db.query(OSAuditEvent)
            .filter(
                OSAuditEvent.entity_type == "supplier_offer",
                OSAuditEvent.entity_id == str(ids["real_offer_id"]),
            )
            .all()
        )
        for row in audits:
            db.delete(row)
        for oid in (ids["real_offer_id"], ids["placeholder_offer_id"]):
            verification = db.query(OSOfferVerification).filter_by(offer_id=oid).first()
            if verification:
                db.delete(verification)
        for oid in (ids["real_offer_id"], ids["placeholder_offer_id"]):
            row = db.get(OSSupplierOffer, oid)
            if row:
                db.delete(row)
        product = db.get(OSProduct, ids["product_id"])
        if product:
            db.delete(product)
        for sid in (ids["real_supplier_id"], ids["placeholder_supplier_id"]):
            row = db.get(OSSupplier, sid)
            if row:
                db.delete(row)
        db.commit()


def test_supplier_verification_board_excludes_marketplace_placeholder():
    ids = _fixture_rows()
    try:
        board = supplier_offer_verification_board(1, product_id=ids["product_id"])

        assert board["ok"] is True
        assert board["count"] == 1
        row = board["items"][0]
        assert row["offer_id"] == ids["real_offer_id"]
        assert row["supplier_code"].startswith("ownerclan_verify_")
        assert row["verification"]["price_known"] is True
        assert row["verification"]["stock_known"] is False
        assert row["dropship_order_ready"] is False
    finally:
        _cleanup(ids)


def test_supplier_verification_requires_values_for_known_flags():
    ids = _fixture_rows()
    try:
        with pytest.raises(ValueError, match="공급가"):
            update_supplier_offer_verification(
                tenant_id=1,
                product_id=ids["product_id"],
                offer_id=ids["real_offer_id"],
                actor="pytest",
                supply_price_krw=None,
                shipping_fee_krw=3000,
                stock_qty=4,
                moq=1,
                price_known=True,
                shipping_fee_known=True,
                stock_known=True,
                moq_known=True,
                variant_identity_verified=True,
            )
    finally:
        _cleanup(ids)


def test_supplier_verification_ignores_unverified_numeric_inputs():
    ids = _fixture_rows()
    try:
        result = update_supplier_offer_verification(
            tenant_id=1,
            product_id=ids["product_id"],
            offer_id=ids["real_offer_id"],
            actor="pytest",
            supply_price_krw=15000,
            shipping_fee_krw=9999,
            stock_qty=777,
            moq=99,
            price_known=True,
            shipping_fee_known=False,
            stock_known=False,
            moq_known=False,
            variant_identity_verified=False,
            verification_source="operator:supplier-page",
            note="공급가만 확인",
        )

        assert result["ok"] is True
        assert result["dropship_order_ready"] is False
        with get_db() as db:
            offer = db.get(OSSupplierOffer, ids["real_offer_id"])
            assert offer is not None
            assert offer.supply_price_krw == 15000
            # Unverified inputs must not leak into canonical commercial facts.
            assert offer.shipping_fee_krw is None
            assert offer.stock_qty is None
            assert offer.moq is None
    finally:
        _cleanup(ids)


def test_supplier_verification_ready_persists_audit_trail():
    ids = _fixture_rows()
    try:
        result = update_supplier_offer_verification(
            tenant_id=1,
            product_id=ids["product_id"],
            offer_id=ids["real_offer_id"],
            actor="owner@example.test",
            supply_price_krw=14500,
            shipping_fee_krw=3000,
            stock_qty=12,
            moq=1,
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=True,
            online_sale_allowed=True,
            authenticity_evidence_known=True,
            authenticity_evidence_available=True,
            verification_source="operator:supplier-page",
            note="공급처 원본 페이지에서 확인",
        )

        assert result["ok"] is True
        assert result["dropship_order_ready"] is True
        assert result["marketplace_mutations_performed"] == 0
        assert result["supplier_mutations_performed"] == 0

        with get_db() as db:
            offer = db.get(OSSupplierOffer, ids["real_offer_id"])
            assert offer is not None
            assert offer.supply_price_krw == 14500
            assert offer.shipping_fee_krw == 3000
            assert offer.stock_qty == 12
            assert offer.moq == 1

            verification = (
                db.query(OSOfferVerification)
                .filter_by(offer_id=ids["real_offer_id"])
                .first()
            )
            assert verification is not None
            assert verification.dropship_order_ready() is True
            assert verification.verification_source == "operator:supplier-page"
            assert verification.verified_at is not None

            audit = (
                db.query(OSAuditEvent)
                .filter(
                    OSAuditEvent.entity_type == "supplier_offer",
                    OSAuditEvent.entity_id == str(ids["real_offer_id"]),
                    OSAuditEvent.action == "supplier_offer.verification.update",
                )
                .order_by(OSAuditEvent.id.desc())
                .first()
            )
            assert audit is not None
            assert audit.actor == "owner@example.test"
            payload = json.loads(audit.data_json)
            assert payload["after"]["supply_price_krw"] == 14500
            assert payload["dropship_order_ready"] is True
            assert payload["marketplace_mutations_performed"] == 0
            assert payload["supplier_mutations_performed"] == 0
    finally:
        _cleanup(ids)



def test_supplier_verification_distinguishes_unknown_from_confirmed_false_compliance():
    ids = _fixture_rows()
    try:
        unknown = update_supplier_offer_verification(
            tenant_id=1,
            product_id=ids["product_id"],
            offer_id=ids["real_offer_id"],
            actor="pytest",
            supply_price_krw=14500,
            shipping_fee_krw=3000,
            stock_qty=12,
            moq=1,
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=False,
            online_sale_allowed=False,
            authenticity_evidence_known=False,
            authenticity_evidence_available=False,
        )
        assert unknown["dropship_order_ready"] is False
        assert unknown["verification"]["online_sale_allowed_known"] is False
        assert unknown["verification"]["authenticity_evidence_known"] is False

        denied = update_supplier_offer_verification(
            tenant_id=1,
            product_id=ids["product_id"],
            offer_id=ids["real_offer_id"],
            actor="pytest",
            supply_price_krw=14500,
            shipping_fee_krw=3000,
            stock_qty=12,
            moq=1,
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=True,
            online_sale_allowed=False,
            authenticity_evidence_known=True,
            authenticity_evidence_available=True,
        )
        assert denied["dropship_order_ready"] is False
        assert denied["verification"]["online_sale_allowed_known"] is True
        assert denied["verification"]["online_sale_allowed"] is False
    finally:
        _cleanup(ids)
