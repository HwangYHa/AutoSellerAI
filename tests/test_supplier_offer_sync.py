from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.models import OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema
from app.os.supplier_offer_sync import refresh_supplier_offers
from app.suppliers.base import NormalizedProduct


class _FakeAdapter:
    def __init__(self, product: NormalizedProduct):
        self.product = product

    def is_available(self) -> bool:
        return True

    def get_product(self, product_id: str):
        assert product_id == self.product.raw_id
        return self.product


def test_supplier_refresh_promotes_only_raw_backed_facts(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}

    with get_db() as db:
        supplier = OSSupplier(
            code="ownerclan",
            name="OwnerClan",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        product = OSProduct(
            tenant_id=1,
            sku=f"SYNC-{token}",
            name="supplier refresh test",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([supplier, product])
        db.flush()
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"OC-{token}",
            supplier_variant_id="",
            supply_price_krw=10000,
            shipping_fee_krw=3500,
            stock_qty=3,
            moq=2,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        db.flush()
        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=True,

            online_sale_allowed=True,
            authenticity_evidence_known=True,
            authenticity_evidence_available=True,
            verification_status="verified",
            verification_source="pytest-manual",
        )
        db.add(verification)
        db.commit()
        ids = {
            "supplier": int(supplier.id),
            "product": int(product.id),
            "offer": int(offer.id),
            "verification": int(verification.id),
        }

    normalized = NormalizedProduct(
        supplier_id="ownerclan",
        raw_id=f"OC-{token}",
        name="supplier refresh test",
        supply_price=12000.0,
        # Legacy compatibility defaults below are intentionally NOT present in raw.
        shipping_fee=3000.0,
        moq=1,
        stock=0,
        options=[],
        raw_data={
            "key": f"OC-{token}",
            "options": [{"quantity": 7}],
        },
    )
    monkeypatch.setattr(
        "app.os.supplier_offer_sync.get_adapter",
        lambda code: _FakeAdapter(normalized),
    )

    try:
        result = refresh_supplier_offers(
            tenant_id=1,
            supplier_codes=["ownerclan"],
            limit=100,
        )
        assert result["errors"] == 0
        assert result["offers_updated"] >= 1

        with get_db() as db:
            offer = db.get(OSSupplierOffer, ids["offer"])
            verification = db.get(OSOfferVerification, ids["verification"])
            assert offer is not None
            assert verification is not None

            # Raw-backed price and option quantities are refreshed.
            assert offer.supply_price_krw == 12000
            assert offer.stock_qty == 7

            # Adapter compatibility defaults are NOT promoted over prior truth.
            assert offer.shipping_fee_krw == 3500
            assert offer.moq == 2
            assert verification.shipping_fee_known is True
            assert verification.moq_known is True
    finally:
        with get_db() as db:
            for model, key in (
                (OSOfferVerification, "verification"),
                (OSSupplierOffer, "offer"),
                (OSProduct, "product"),
                (OSSupplier, "supplier"),
            ):
                row = db.get(model, ids.get(key, 0))
                if row:
                    db.delete(row)
            db.commit()


def test_optioned_supplier_refresh_revokes_variant_identity_readiness(monkeypatch):
    ensure_os_schema()
    token = uuid4().hex
    ids: dict[str, int] = {}

    with get_db() as db:
        supplier = OSSupplier(
            code="ownerclan",
            name="OwnerClan",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        product = OSProduct(
            tenant_id=1,
            sku=f"OPTION-{token}",
            name="option identity test",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([supplier, product])
        db.flush()
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"OC-OPT-{token}",
            supplier_variant_id="",
            supply_price_krw=10000,
            shipping_fee_krw=3000,
            stock_qty=10,
            moq=1,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        db.flush()
        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed_known=True,

            online_sale_allowed=True,
            authenticity_evidence_known=True,
            authenticity_evidence_available=True,
            verification_status="verified",
            verification_source="pytest",
        )
        db.add(verification)
        db.commit()
        ids = {
            "supplier": int(supplier.id),
            "product": int(product.id),
            "offer": int(offer.id),
            "verification": int(verification.id),
        }

    normalized = NormalizedProduct(
        supplier_id="ownerclan",
        raw_id=f"OC-OPT-{token}",
        name="option identity test",
        supply_price=10000,
        options=[{"name": "색상", "values": ["블랙", "화이트"]}],
        raw_data={
            "key": f"OC-OPT-{token}",
            "options": [
                {"quantity": 5, "optionAttributes": [{"name": "색상", "value": "블랙"}]},
                {"quantity": 5, "optionAttributes": [{"name": "색상", "value": "화이트"}]},
            ],
            "shippingFee": 3000,
            "moq": 1,
        },
    )
    monkeypatch.setattr(
        "app.os.supplier_offer_sync.get_adapter",
        lambda code: _FakeAdapter(normalized),
    )

    try:
        refresh_supplier_offers(
            tenant_id=1,
            supplier_codes=["ownerclan"],
            limit=100,
        )
        with get_db() as db:
            verification = db.get(OSOfferVerification, ids["verification"])
            assert verification is not None
            assert verification.variant_identity_verified is False
            assert verification.verification_status == "needs_review"
            assert verification.dropship_order_ready() is False
    finally:
        with get_db() as db:
            for model, key in (
                (OSOfferVerification, "verification"),
                (OSSupplierOffer, "offer"),
                (OSProduct, "product"),
                (OSSupplier, "supplier"),
            ):
                row = db.get(model, ids.get(key, 0))
                if row:
                    db.delete(row)
            db.commit()
