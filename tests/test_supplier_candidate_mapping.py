from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.models import OSProduct, OSProductVariant, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_mapping_service import (
    _candidate_evidence,
    _catalog_item_from_candidate,
    link_supplier_candidate,
)
from app.suppliers.base import NormalizedProduct


def test_ownerclan_candidate_uses_only_raw_evidence_for_commercial_facts():
    product = NormalizedProduct(
        supplier_id="ownerclan",
        raw_id="W12345",
        name="오너클랜 테스트",
        supply_price=12000,
        stock=999,
        shipping_fee=3000,
        moq=1,
        options=[{"name": "색상", "values": ["검정", "흰색"]}],
        raw_data={
            "key": "W12345",
            "options": [
                {"price": 12000, "quantity": 3, "optionAttributes": [{"name": "색상", "value": "검정"}]},
                {"price": 12500, "quantity": 4, "optionAttributes": [{"name": "색상", "value": "흰색"}]},
            ],
        },
    )

    evidence = _candidate_evidence(product)

    assert evidence["price_known"] is True
    assert evidence["stock_known"] is True
    assert evidence["stock_qty"] == 7
    assert evidence["shipping_fee_known"] is False
    assert evidence["shipping_fee_krw"] is None
    assert evidence["moq_known"] is False
    assert evidence["moq"] is None
    assert evidence["variant_identity_verified"] is False

    item = _catalog_item_from_candidate(product)
    assert item.supply_price_krw == 12000
    assert item.stock_qty == 7
    assert item.shipping_fee_krw is None
    assert item.moq is None
    assert len(item.variants) == 1
    assert item.variants[0].supplier_variant_id == ""


def test_onchannel_compatibility_defaults_never_become_verified_facts():
    product = NormalizedProduct(
        supplier_id="onchannel",
        raw_id="123456",
        name="온채널 테스트",
        supply_price=8900,
        stock=999,
        shipping_fee=3000,
        moq=1,
        options=[],
        raw_data={
            "source": "onchannel",
            "source_id": "123456",
            "buyCnt": 1,
        },
    )

    evidence = _candidate_evidence(product)

    assert evidence["price_known"] is True
    assert evidence["stock_known"] is False
    assert evidence["stock_qty"] is None
    assert evidence["shipping_fee_known"] is False
    assert evidence["shipping_fee_krw"] is None
    assert evidence["moq_known"] is False
    assert evidence["moq"] is None
    assert evidence["variant_identity_verified"] is True

    item = _catalog_item_from_candidate(product)
    assert item.supply_price_krw == 8900
    assert item.stock_qty is None
    assert item.shipping_fee_krw is None
    assert item.moq is None


def test_explicit_supplier_link_preserves_existing_master_product_fields(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    sku = f"MAP-LINK-{token}"
    supplier_product_id = f"ON-{token}"

    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=sku,
            name="마켓에서 운영 중인 상품명",
            brand="판매자 브랜드",
            category="판매자 카테고리",
            origin="대한민국",
            material="판매자 소재",
            status="active",
            product_type="dropship",
            content_json='{"preserve": true}',
        )
        db.add(product)
        db.commit()
        db.refresh(product)
        product_id = int(product.id)

    mapped = NormalizedProduct(
        supplier_id="onchannel",
        raw_id=supplier_product_id,
        raw_url=f"https://example.test/{supplier_product_id}",
        name="공급처 원본 상품명",
        supply_price=11000,
        stock=999,
        shipping_fee=3000,
        moq=1,
        category="공급처 카테고리",
        brand="공급처 브랜드",
        origin="중국",
        material="공급처 소재",
        raw_data={"source": "onchannel", "source_id": supplier_product_id},
    )

    class FakeAdapter:
        def is_available(self):
            return True

        def get_product(self, product_id_value):
            assert product_id_value == supplier_product_id
            return mapped

    monkeypatch.setattr(
        "app.os.supplier_mapping_service.get_adapter",
        lambda code: FakeAdapter() if code == "onchannel" else None,
    )

    try:
        result = link_supplier_candidate(
            tenant_id=1,
            product_id=product_id,
            supplier_code="onchannel",
            supplier_product_id=supplier_product_id,
        )

        assert result["ok"] is True
        assert result["dropship_order_ready"] is False
        assert result["supplier_mutations_performed"] == 0
        assert result["marketplace_mutations_performed"] == 0
        assert result["verification"]["price_known"] is True
        assert result["verification"]["stock_known"] is False
        assert result["verification"]["shipping_fee_known"] is False
        assert result["verification"]["moq_known"] is False

        with get_db() as db:
            product = db.get(OSProduct, product_id)
            assert product is not None
            assert product.name == "마켓에서 운영 중인 상품명"
            assert product.brand == "판매자 브랜드"
            assert product.category == "판매자 카테고리"
            assert product.origin == "대한민국"
            assert product.material == "판매자 소재"
            assert product.content_json == '{"preserve": true}'

            offer = (
                db.query(OSSupplierOffer)
                .filter_by(
                    product_id=product_id,
                    supplier_product_id=supplier_product_id,
                )
                .first()
            )
            assert offer is not None
            assert offer.supply_price_krw == 11000
            assert offer.stock_qty is None
            verification = (
                db.query(OSOfferVerification)
                .filter_by(offer_id=int(offer.id))
                .first()
            )
            assert verification is not None
            assert verification.price_known is True
            assert verification.stock_known is False
            assert verification.shipping_fee_known is False
            assert verification.moq_known is False
    finally:
        with get_db() as db:
            offers = db.query(OSSupplierOffer).filter_by(product_id=product_id).all()
            for offer in offers:
                verification = db.query(OSOfferVerification).filter_by(offer_id=int(offer.id)).first()
                if verification:
                    db.delete(verification)
                db.delete(offer)
            variants = db.query(OSProductVariant).filter_by(product_id=product_id).all()
            for variant in variants:
                db.delete(variant)
            product = db.get(OSProduct, product_id)
            if product:
                db.delete(product)
            db.commit()
