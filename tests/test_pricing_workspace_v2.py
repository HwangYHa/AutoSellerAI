from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.live_ops_read_model import pricing_board
from app.os.models import OSListing, OSProduct, OSSupplier, OSSupplierOffer
from app.os.product_bulk import create_listing_price_proposals
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


client = TestClient(app)


def _create_product_listing(*, platform: str = "coupang", sale_price: int = 20000):
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"PRICE-{token}",
            name=f"가격센터 테스트 {token}",
            brand="pytest-brand",
            category="pytest",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform=platform,
            account_key=f"pytest-{token}",
            external_product_id=f"EXT-{token}",
            status="active",
            sale_price_krw=sale_price,
            title=product.name,
            error="",
        )
        db.add(listing)
        db.commit()
        return {
            "token": token,
            "product_id": int(product.id),
            "listing_id": int(listing.id),
            "sku": product.sku,
        }


def _add_offer(
    ids,
    *,
    supplier_code: str,
    supply_price: int,
    shipping_fee: int,
    verified: bool | None,
):
    with get_db() as db:
        supplier = OSSupplier(
            code=f"{supplier_code}-{ids['token'][:8]}-{uuid4().hex[:4]}",
            name=supplier_code,
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        db.add(supplier)
        db.flush()
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=ids["product_id"],
            supplier_product_id=f"SUP-{uuid4().hex}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=supply_price,
            shipping_fee_krw=shipping_fee,
            stock_qty=10,
            moq=1,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        db.flush()
        verification_id = None
        if verified is not None:
            verification = OSOfferVerification(
                offer_id=int(offer.id),
                price_known=verified,
                shipping_fee_known=verified,
                stock_known=verified,
                moq_known=verified,
                variant_identity_verified=verified,
                online_sale_allowed=False,
                authenticity_evidence_available=False,
                verification_source="pytest",
                note="",
            )
            db.add(verification)
            db.flush()
            verification_id = int(verification.id)
        db.commit()
        return {
            "supplier_id": int(supplier.id),
            "offer_id": int(offer.id),
            "verification_id": verification_id,
        }


def _cleanup(ids, offers):
    with get_db() as db:
        for item in offers:
            verification = (
                db.query(OSOfferVerification)
                .filter_by(offer_id=item["offer_id"])
                .first()
            )
            if verification:
                db.delete(verification)
        for item in offers:
            offer = db.get(OSSupplierOffer, item["offer_id"])
            if offer:
                db.delete(offer)
        listing = db.get(OSListing, ids["listing_id"])
        if listing:
            db.delete(listing)
        product = db.get(OSProduct, ids["product_id"])
        if product:
            db.delete(product)
        for item in offers:
            supplier = db.get(OSSupplier, item["supplier_id"])
            if supplier:
                db.delete(supplier)
        db.commit()


def test_pricing_board_uses_verified_cost_not_cheapest_unverified_offer():
    ids = _create_product_listing(sale_price=20000)
    offers = [
        _add_offer(
            ids,
            supplier_code="cheap-unverified",
            supply_price=5000,
            shipping_fee=0,
            verified=False,
        ),
        _add_offer(
            ids,
            supplier_code="verified",
            supply_price=15000,
            shipping_fee=3000,
            verified=True,
        ),
    ]
    try:
        board = pricing_board(
            1,
            keyword=ids["sku"],
            platform="coupang",
            limit=100,
        )
        assert board["count"] == 1
        row = board["items"][0]
        assert row["cost_verified"] is True
        assert row["cost_status"] == "VERIFIED"
        assert row["supply_price_krw"] == 15000
        assert row["supplier_shipping_krw"] == 3000
        assert row["risk"] == "NEGATIVE"
        assert row["estimated_contribution_krw"] == -100
        assert row["recommended_price_krw"] == 21000
        assert row["recommended_price_krw"] <= int(row["sale_price_krw"] * 1.05)
        assert row["uncapped_target_price_krw"] > row["recommended_price_krw"]
        assert row["recommendation_capped"] is True
        assert row["proposal_eligible"] is True
        assert board["metrics"]["cost_verified"] == 1
        assert board["metrics"]["proposal_eligible"] == 1
        assert board["policy"]["max_price_increase_rate"] == 0.05
    finally:
        _cleanup(ids, offers)


def test_pricing_board_marks_real_offer_without_verification_as_unverified():
    ids = _create_product_listing(sale_price=30000)
    offers = [
        _add_offer(
            ids,
            supplier_code="real-no-verification",
            supply_price=10000,
            shipping_fee=3000,
            verified=None,
        ),
    ]
    try:
        board = pricing_board(1, keyword=ids["sku"], limit=100)
        assert board["count"] == 1
        row = board["items"][0]
        assert row["cost_verified"] is False
        assert row["cost_status"] == "UNVERIFIED"
        assert row["risk"] == "COST_UNKNOWN"
        assert row["supply_price_krw"] == 0
        assert row["recommended_price_krw"] == 0
        assert row["proposal_eligible"] is False
        assert board["metrics"]["cost_unverified"] == 1
        assert board["metrics"]["no_supplier_offer"] == 0
    finally:
        _cleanup(ids, offers)


def test_pricing_api_filters_risk_and_platform():
    ids = _create_product_listing(platform="smartstore", sale_price=30000)
    offers = [
        _add_offer(
            ids,
            supplier_code="verified-filter",
            supply_price=5000,
            shipping_fee=1000,
            verified=True,
        ),
    ]
    try:
        response = client.get(
            "/api/v4/pricing",
            params={
                "keyword": ids["sku"],
                "platform": "smartstore",
                "risk": "OK",
                "limit": 100,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        assert body["items"][0]["listing_id"] == ids["listing_id"]

        hidden = client.get(
            "/api/v4/pricing",
            params={
                "keyword": ids["sku"],
                "platform": "coupang",
                "limit": 100,
            },
        )
        assert hidden.status_code == 200
        assert hidden.json()["count"] == 0
    finally:
        _cleanup(ids, offers)


def test_listing_price_proposals_are_listing_scoped_and_verified_only(monkeypatch):
    rows = [
        {
            "listing_id": 11,
            "product_id": 101,
            "offer_id": 201,
            "supplier_code": "onchannel",
            "verification_source": "operator:supplier-page",
            "sku": "SKU-101",
            "product_name": "위험상품",
            "platform": "coupang",
            "external_product_id": "CP-101",
            "sale_price_krw": 20000,
            "cost_verified": True,
            "supply_price_krw": 15000,
            "supplier_shipping_krw": 3000,
            "estimated_fee_rate": 0.105,
            "estimated_margin_rate": -0.005,
            "target_margin_rate": 0.36,
            "recommended_price_krw": 21000,
            "uncapped_target_price_krw": 33650,
            "recommendation_capped": True,
            "max_price_increase_rate": 0.05,
            "risk": "NEGATIVE",
            "proposal_eligible": True,
        },
        {
            "listing_id": 12,
            "product_id": 102,
            "offer_id": None,
            "supplier_code": "",
            "verification_source": "",
            "sku": "SKU-102",
            "product_name": "미검증상품",
            "platform": "smartstore",
            "external_product_id": "NV-102",
            "sale_price_krw": 30000,
            "cost_verified": False,
            "supply_price_krw": 0,
            "supplier_shipping_krw": 0,
            "estimated_fee_rate": 0.06,
            "estimated_margin_rate": 0,
            "target_margin_rate": 0.36,
            "recommended_price_krw": 0,
            "uncapped_target_price_krw": 0,
            "recommendation_capped": False,
            "max_price_increase_rate": 0.05,
            "risk": "COST_UNKNOWN",
            "proposal_eligible": False,
        },
    ]
    monkeypatch.setattr(
        "app.os.product_bulk.pricing_board",
        lambda tenant_id, limit, listing_ids: {
            "items": rows,
            "metrics": {},
            "policy": {},
        },
    )
    calls = []

    def fake_create(**kwargs):
        calls.append(kwargs)
        return {"id": 501, "approval_id": 601}

    monkeypatch.setattr(
        "app.os.product_bulk.create_ai_action_proposal",
        fake_create,
    )

    result = create_listing_price_proposals(
        tenant_id=1,
        listing_ids=[11, 12],
        requested_by="pytest",
    )

    assert result["selected_listings"] == 2
    assert result["eligible_listings"] == 1
    assert result["proposal_count"] == 1
    assert result["skipped_listings"] == 1
    assert result["marketplace_mutations_performed"] == 0
    assert len(calls) == 1
    assert calls[0]["payload"]["listing_id"] == 11
    assert calls[0]["payload"]["price_krw"] == 21000
    assert calls[0]["evidence"]["cost_verified"] is True
    assert calls[0]["evidence"]["recommendation_capped"] is True
    assert calls[0]["status"] == "approval_required"
