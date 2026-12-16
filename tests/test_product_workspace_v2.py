from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.models import OSListing, OSProduct, OSSupplier, OSSupplierOffer
from app.os.product_bulk import create_bulk_price_proposals
from app.os.schema import ensure_os_schema


client = TestClient(app)


def test_product_workspace_api_supports_channel_and_operations_fields():
    ensure_os_schema()
    token = uuid4().hex
    supplier_code = f"pytest-{token[:12]}"
    sku = f"WORKSPACE-{token}"

    with get_db() as db:
        supplier = OSSupplier(
            code=supplier_code,
            name="Workspace Supplier",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        db.add(supplier)
        db.flush()

        product = OSProduct(
            tenant_id=1,
            sku=sku,
            name="Workspace product",
            brand="Workspace",
            category="pytest",
            origin="KR",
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
            platform="coupang",
            account_key="default",
            external_product_id=f"CP-{token}",
            status="active",
            sale_price_krw=25900,
            title="Workspace product",
            error="",
        )
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"SUP-{token}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=14000,
            shipping_fee_krw=3000,
            stock_qty=8,
            status="active",
            raw_json="{}",
        )
        db.add_all([listing, offer])
        db.commit()
        supplier_id = int(supplier.id)
        product_id = int(product.id)
        listing_id = int(listing.id)
        offer_id = int(offer.id)

    try:
        response = client.get(
            "/api/v4/products",
            params={"keyword": sku, "channel": "coupang", "limit": 100},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        row = body["items"][0]
        assert row["id"] == product_id
        assert row["channels"] == ["coupang"]
        assert row["supplier_name"] == "Workspace Supplier"
        assert row["supplier_count"] == 1
        assert row["best_supply_price_krw"] == 14000
        assert row["supplier_stock_qty"] == 8
        assert row["min_sale_price_krw"] == 25900
        assert row["max_sale_price_krw"] == 25900
        assert row["active_listing_count"] == 1
        assert row["paused_listing_count"] == 0

        hidden = client.get(
            "/api/v4/products",
            params={"keyword": sku, "channel": "smartstore", "limit": 100},
        )
        assert hidden.status_code == 200
        assert hidden.json()["items"] == []
    finally:
        with get_db() as db:
            offer = db.get(OSSupplierOffer, offer_id)
            if offer:
                db.delete(offer)
            listing = db.get(OSListing, listing_id)
            if listing:
                db.delete(listing)
            product = db.get(OSProduct, product_id)
            if product:
                db.delete(product)
            supplier = db.get(OSSupplier, supplier_id)
            if supplier:
                db.delete(supplier)
            db.commit()


def test_bulk_price_proposals_are_approval_only_and_never_mutate_marketplace(monkeypatch):
    monkeypatch.setattr(
        "app.os.product_bulk.pricing_board",
        lambda tenant_id, limit, product_ids: {
            "items": [
                {
                    "listing_id": 10,
                    "product_id": 101,
                    "sku": "SKU-101",
                    "product_name": "Risk product",
                    "platform": "coupang",
                    "external_product_id": "CP-101",
                    "sale_price_krw": 20000,
                    "cost_verified": True,
                    "supply_price_krw": 17000,
                    "supplier_shipping_krw": 3000,
                    "estimated_fee_rate": 0.105,
                    "estimated_margin_rate": -0.05,
                    "target_margin_rate": 0.15,
                    "recommended_price_krw": 26000,
                    "risk": "NEGATIVE",
                },
                {
                    "listing_id": 11,
                    "product_id": 102,
                    "sku": "SKU-102",
                    "product_name": "Healthy product",
                    "platform": "smartstore",
                    "external_product_id": "NV-102",
                    "sale_price_krw": 30000,
                    "cost_verified": True,
                    "supply_price_krw": 10000,
                    "supplier_shipping_krw": 3000,
                    "estimated_fee_rate": 0.06,
                    "estimated_margin_rate": 0.35,
                    "target_margin_rate": 0.15,
                    "recommended_price_krw": 18000,
                    "risk": "OK",
                },
            ]
        },
    )

    calls = []

    def fake_proposal(**kwargs):
        calls.append(kwargs)
        return {
            "id": 77,
            "approval_id": 88,
            "status": "approval_required",
        }

    monkeypatch.setattr(
        "app.os.product_bulk.create_ai_action_proposal",
        fake_proposal,
    )

    result = create_bulk_price_proposals(
        tenant_id=1,
        product_ids=[101, 102],
        requested_by="pytest",
    )

    assert result["ok"] is True
    assert result["selected_products"] == 2
    assert result["eligible_listings"] == 1
    assert result["proposal_count"] == 1
    assert result["proposal_ids"] == [77]
    assert result["approval_ids"] == [88]
    assert result["marketplace_mutations_performed"] == 0

    assert len(calls) == 1
    call = calls[0]
    assert call["action_type"] == "marketplace.price.update"
    assert call["status"] == "approval_required"
    assert call["payload"]["product_id"] == 101
    assert call["payload"]["price_krw"] == 26000
    assert call["risk_level"] == "high"


def test_bulk_price_proposal_api_route_is_not_shadowed(monkeypatch):
    monkeypatch.setattr(
        "app.os.api_v4.create_bulk_price_proposals",
        lambda **kwargs: {
            "ok": True,
            "selected_products": len(kwargs["product_ids"]),
            "eligible_listings": 0,
            "proposal_count": 0,
            "proposal_ids": [],
            "approval_ids": [],
            "skipped_products": len(kwargs["product_ids"]),
            "marketplace_mutations_performed": 0,
        },
    )
    response = client.post(
        "/api/v4/products/bulk/price-proposals",
        json={"product_ids": [1, 2]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["selected_products"] == 2
    assert body["marketplace_mutations_performed"] == 0
