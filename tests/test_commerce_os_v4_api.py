from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.models import OSProduct
from app.os.saas_models import OSTenant
from app.os.schema import ensure_os_schema


client = TestClient(app)


def test_v4_meta_and_overview_contract():
    ensure_os_schema()
    meta = client.get("/api/v4/meta")
    assert meta.status_code == 200
    body = meta.json()
    assert body["api_version"] == "v4"
    assert body["tenant_id"] == 1
    assert "coupang" in body["marketplaces"]
    assert "smartstore" in body["marketplaces"]
    assert "marketplace.listing.publish" in body["command_types"]

    overview = client.get("/api/v4/overview")
    assert overview.status_code == 200
    assert set(overview.json()) == {"metrics", "attention"}


def test_v4_products_are_tenant_isolated():
    ensure_os_schema()
    slug = f"tenant-{uuid4().hex}"
    sku_default = f"V4-DEFAULT-{uuid4().hex}"
    sku_other = f"V4-OTHER-{uuid4().hex}"

    with get_db() as db:
        tenant = OSTenant(
            slug=slug,
            name="API isolation tenant",
            status="active",
            plan_code="test",
            settings_json="{}",
        )
        db.add(tenant)
        db.flush()
        tenant_id = int(tenant.id)
        default_product = OSProduct(
            tenant_id=1,
            sku=sku_default,
            name="default tenant product",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        other_product = OSProduct(
            tenant_id=tenant_id,
            sku=sku_other,
            name="other tenant product",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([default_product, other_product])
        db.commit()
        default_id = int(default_product.id)
        other_id = int(other_product.id)

    try:
        default_response = client.get("/api/v4/products", params={"keyword": sku_default})
        assert default_response.status_code == 200
        default_ids = {row["id"] for row in default_response.json()["items"]}
        assert default_id in default_ids
        assert other_id not in default_ids

        other_response = client.get(
            "/api/v4/products",
            params={"keyword": sku_other},
            headers={"X-AutoSeller-Tenant": str(tenant_id)},
        )
        assert other_response.status_code == 200
        other_ids = {row["id"] for row in other_response.json()["items"]}
        assert other_id in other_ids
        assert default_id not in other_ids
    finally:
        with get_db() as db:
            for product_id in (default_id, other_id):
                row = db.get(OSProduct, product_id)
                if row:
                    db.delete(row)
            tenant = db.get(OSTenant, tenant_id)
            if tenant:
                db.delete(tenant)
            db.commit()


def test_v4_rejects_unknown_tenant():
    response = client.get(
        "/api/v4/overview",
        headers={"X-AutoSeller-Tenant": "99999999"},
    )
    assert response.status_code == 404


def test_v4_command_requires_existing_approved_request():
    response = client.post("/api/v4/commands/listing-publish/99999999")
    assert response.status_code == 404



def test_v4_fulfillment_and_pricing_boards_are_tenant_scoped_contracts():
    fulfillment = client.get("/api/v4/fulfillment", params={"limit": 20})
    assert fulfillment.status_code == 200
    fbody = fulfillment.json()
    assert set(fbody) == {"metrics", "items"}
    assert "approval_wait" in fbody["metrics"]

    pricing = client.get("/api/v4/pricing", params={"limit": 20})
    assert pricing.status_code == 200
    pbody = pricing.json()
    assert set(pbody) == {"metrics", "policy", "items"}
    assert pbody["policy"]["fee_estimated"] is True
    assert "target_margin_rate" in pbody["policy"]



def test_v4_inventory_and_settlement_boards_are_tenant_scoped_contracts():
    inventory = client.get("/api/v4/inventory", params={"limit": 20})
    assert inventory.status_code == 200
    ibody = inventory.json()
    assert set(ibody) == {"metrics", "freshness_hours", "items"}
    assert "unknown_stock" in ibody["metrics"]

    settlement = client.get("/api/v4/settlement", params={"limit": 20})
    assert settlement.status_code == 200
    sbody = settlement.json()
    assert set(sbody) == {"metrics", "items"}
    assert "net_profit_krw" in sbody["metrics"]
    assert "total_cost_krw" in sbody["metrics"]
