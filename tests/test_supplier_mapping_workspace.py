from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db import get_db
from app.os.api import app
from app.os.models import OSListing, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


client = TestClient(app)


def test_supplier_mapping_board_distinguishes_placeholder_verification_and_ready():
    ensure_os_schema()
    token = uuid4().hex

    created = {
        "product_ids": [],
        "listing_ids": [],
        "offer_ids": [],
        "supplier_ids": [],
        "verification_ids": [],
    }

    with get_db() as db:
        suppliers = [
            OSSupplier(
                code=f"coupang_import_{token[:8]}",
                name="쿠팡 가져오기",
                enabled=False,
                capabilities_json="[]",
                connection_status="unknown",
            ),
            OSSupplier(
                code=f"ownerclan_{token[:8]}",
                name="오너클랜",
                enabled=True,
                capabilities_json="[]",
                connection_status="ok",
            ),
            OSSupplier(
                code=f"onchannel_{token[:8]}",
                name="온채널",
                enabled=True,
                capabilities_json="[]",
                connection_status="ok",
            ),
        ]
        db.add_all(suppliers)
        db.flush()
        created["supplier_ids"] = [int(x.id) for x in suppliers]

        products = []
        for suffix in ("MAP", "VERIFY", "READY"):
            row = OSProduct(
                tenant_id=1,
                sku=f"{suffix}-{token}",
                name=f"{suffix} product {token}",
                brand="",
                category="",
                origin="",
                material="",
                status="active",
                product_type="dropship",
                content_json="{}",
            )
            db.add(row)
            db.flush()
            products.append(row)
        created["product_ids"] = [int(x.id) for x in products]

        listing = OSListing(
            tenant_id=1,
            product_id=int(products[0].id),
            platform="coupang",
            account_key="default",
            external_product_id=f"CP-{token}",
            status="active",
            sale_price_krw=25000,
            title="placeholder",
            error="",
        )
        db.add(listing)
        db.flush()
        created["listing_ids"].append(int(listing.id))

        offers = [
            OSSupplierOffer(
                supplier_id=int(suppliers[0].id),
                product_id=int(products[0].id),
                supplier_product_id=f"IMPORT-{token}",
                supplier_variant_id="",
                supply_price_krw=None,
                shipping_fee_krw=None,
                stock_qty=None,
                moq=None,
                status="active",
                raw_json="{}",
            ),
            OSSupplierOffer(
                supplier_id=int(suppliers[1].id),
                product_id=int(products[1].id),
                supplier_product_id=f"OC-{token}",
                supplier_variant_id="",
                supply_price_krw=13000,
                shipping_fee_krw=3000,
                stock_qty=8,
                moq=1,
                status="active",
                raw_json="{}",
            ),
            OSSupplierOffer(
                supplier_id=int(suppliers[2].id),
                product_id=int(products[2].id),
                supplier_product_id=f"ON-{token}",
                supplier_variant_id="",
                supply_price_krw=14000,
                shipping_fee_krw=3000,
                stock_qty=12,
                moq=1,
                status="active",
                raw_json="{}",
            ),
        ]
        db.add_all(offers)
        db.flush()
        created["offer_ids"] = [int(x.id) for x in offers]

        verification = OSOfferVerification(
            offer_id=int(offers[2].id),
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
            note="",
            verified_at=datetime.utcnow(),
        )
        db.add(verification)
        db.commit()
        created["verification_ids"].append(int(verification.id))

    try:
        response = client.get(
            "/api/v4/product-mapping",
            params={"keyword": token, "limit": 100},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 3
        by_sku = {row["sku"]: row for row in body["items"]}

        placeholder = by_sku[f"MAP-{token}"]
        assert placeholder["mapping_status"] == "NEEDS_SUPPLIER_MAPPING"
        assert placeholder["real_offer_count"] == 0
        assert placeholder["placeholder_suppliers"]
        assert placeholder["channels"] == ["coupang"]

        needs_verification = by_sku[f"VERIFY-{token}"]
        assert needs_verification["mapping_status"] == "NEEDS_VERIFICATION"
        assert needs_verification["real_offer_count"] == 1
        assert needs_verification["verified_ready_offer_count"] == 0
        assert "공급정보 검증 레코드 없음" in needs_verification["issues"]

        ready = by_sku[f"READY-{token}"]
        assert ready["mapping_status"] == "READY"
        assert ready["verified_ready_offer_count"] == 1
        assert ready["best_supply_price_krw"] == 14000
        assert ready["stock_qty"] == 12
        assert ready["issues"] == []

        filtered = client.get(
            "/api/v4/product-mapping",
            params={"keyword": token, "status": "READY", "limit": 100},
        )
        assert filtered.status_code == 200
        fbody = filtered.json()
        assert fbody["count"] == 1
        assert fbody["items"][0]["sku"] == f"READY-{token}"

        # Metrics remain global for the search, not only the selected status tab.
        assert fbody["metrics"]["products"] == 3
        assert fbody["metrics"]["needs_supplier_mapping"] == 1
        assert fbody["metrics"]["needs_verification"] == 1
        assert fbody["metrics"]["ready"] == 1
    finally:
        with get_db() as db:
            for vid in created["verification_ids"]:
                row = db.get(OSOfferVerification, vid)
                if row:
                    db.delete(row)
            for oid in created["offer_ids"]:
                row = db.get(OSSupplierOffer, oid)
                if row:
                    db.delete(row)
            for lid in created["listing_ids"]:
                row = db.get(OSListing, lid)
                if row:
                    db.delete(row)
            for pid in created["product_ids"]:
                row = db.get(OSProduct, pid)
                if row:
                    db.delete(row)
            for sid in created["supplier_ids"]:
                row = db.get(OSSupplier, sid)
                if row:
                    db.delete(row)
            db.commit()
