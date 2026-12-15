from __future__ import annotations

from app.db import Listing, Product, get_db, init_db
from app.sync.catalog_sync import _coupang_item, _smartstore_search_page, _sync
from app.services.data_graph import MarketplaceIdentity, ensure_data_graph_schema


def test_smartstore_search_uses_official_post_endpoint(monkeypatch):
    captured = {}

    class FakeUploader:
        def _headers(self):
            return {"Authorization": "Bearer test"}

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {"contents": [], "totalPages": 0, "last": True}

    def fake_post(url, headers, json, timeout):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        captured["timeout"] = timeout
        return FakeResponse()

    monkeypatch.setattr("app.sync.catalog_sync.httpx.post", fake_post)
    result = _smartstore_search_page(FakeUploader(), page=2, page_size=500)

    assert result["contents"] == []
    assert captured["url"].endswith("/external/v1/products/search")
    assert captured["json"]["page"] == 2
    assert captured["json"]["size"] == 500
    assert captured["json"]["orderType"] == "MOD_DATE"


def test_existing_marketplace_product_is_updated_not_skipped():
    init_db()
    platform = "smartstore"
    platform_id = "SYNC-TEST-20260811"
    sku = f"IMPORT-{platform}-{platform_id}"

    with get_db() as db:
        listings = db.query(Listing).filter_by(platform=platform, platform_id=platform_id).all()
        for row in listings:
            db.delete(row)
        product = db.query(Product).filter_by(sku=sku).first()
        if product:
            db.delete(product)
        db.commit()

    first = _sync(platform, [{
        "platform_id": platform_id,
        "name": "외부 등록 테스트 상품",
        "price": 19900,
        "category": "생활 > 테스트",
        "brand": "테스트브랜드",
        "image": "https://example.com/one.jpg",
        "status": "SALE",
    }])
    assert first["created"] == 1

    second = _sync(platform, [{
        "platform_id": platform_id,
        "name": "판매자센터에서 수정한 상품명",
        "price": 23900,
        "category": "생활 > 수정",
        "brand": "수정브랜드",
        "image": "https://example.com/two.jpg",
        "status": "SALE",
    }])
    assert second["updated"] == 1
    assert second["skipped"] == 0

    with get_db() as db:
        product = db.query(Product).filter_by(sku=sku).first()
        assert product is not None
        assert product.name == "판매자센터에서 수정한 상품명"
        assert product.sell_price == 23900
        assert product.category == "생활 > 수정"
        assert product.brand == "수정브랜드"

        listing = db.query(Listing).filter_by(platform=platform, platform_id=platform_id).first()
        assert listing is not None
        db.delete(listing)
        db.delete(product)
        db.commit()


def test_catalog_sync_persists_coupang_and_smartstore_marketplace_identities():
    init_db()
    ensure_data_graph_schema()

    coupang_id = "CP-ID-20261215"
    vendor_id = "VENDOR-ID-20261215"
    seller_item_id = "SELLER-ITEM-20261215"
    smartstore_id = "SS-ID-20261215"
    channel_id = "CHANNEL-ID-20261215"

    # Clean any leftovers from a previous interrupted test run.
    with get_db() as db:
        for platform, value in [
            ("coupang", coupang_id),
            ("smartstore", smartstore_id),
        ]:
            listing = db.query(Listing).filter_by(platform=platform, platform_id=value).first()
            if listing:
                product = db.get(Product, listing.product_id)
                db.delete(listing)
                if product and str(product.sku or "").startswith("IMPORT-"):
                    db.delete(product)
        for value in (coupang_id, vendor_id, seller_item_id, smartstore_id, channel_id):
            for identity in db.query(MarketplaceIdentity).filter_by(identity_value=value).all():
                db.delete(identity)
        db.commit()

    coupang_item = _coupang_item(
        {"sellerProductId": coupang_id, "sellerProductName": "쿠팡 identity 테스트"},
        {
            "sellerProductId": coupang_id,
            "sellerProductName": "쿠팡 identity 테스트",
            "items": [{
                "vendorItemId": vendor_id,
                "sellerProductItemId": seller_item_id,
                "salePrice": 19900,
            }],
        },
    )
    smartstore_item = {
        "platform_id": smartstore_id,
        "channel_product_no": channel_id,
        "name": "스마트스토어 identity 테스트",
        "price": 21900,
        "category": "",
        "brand": "",
        "images": [],
        "status": "SALE",
    }

    try:
        assert _sync("coupang", [coupang_item])["failed"] == 0
        assert _sync("smartstore", [smartstore_item])["failed"] == 0

        with get_db() as db:
            coupang_listing = db.query(Listing).filter_by(
                platform="coupang", platform_id=coupang_id
            ).first()
            smartstore_listing = db.query(Listing).filter_by(
                platform="smartstore", platform_id=smartstore_id
            ).first()
            assert coupang_listing is not None
            assert smartstore_listing is not None

            coupang_pairs = {
                (row.identity_type, row.identity_value)
                for row in db.query(MarketplaceIdentity).filter_by(
                    platform="coupang",
                    product_id=coupang_listing.product_id,
                ).all()
                if row.identity_value in {coupang_id, vendor_id, seller_item_id}
            }
            assert coupang_pairs == {
                ("seller_product_id", coupang_id),
                ("vendor_item_id", vendor_id),
                ("seller_product_item_id", seller_item_id),
            }

            smartstore_pairs = {
                (row.identity_type, row.identity_value)
                for row in db.query(MarketplaceIdentity).filter_by(
                    platform="smartstore",
                    product_id=smartstore_listing.product_id,
                ).all()
                if row.identity_value in {smartstore_id, channel_id}
            }
            assert smartstore_pairs == {
                ("origin_product_no", smartstore_id),
                ("channel_product_no", channel_id),
            }
    finally:
        with get_db() as db:
            for value in (coupang_id, vendor_id, seller_item_id, smartstore_id, channel_id):
                for identity in db.query(MarketplaceIdentity).filter_by(identity_value=value).all():
                    db.delete(identity)
            for platform, value in [
                ("coupang", coupang_id),
                ("smartstore", smartstore_id),
            ]:
                listing = db.query(Listing).filter_by(platform=platform, platform_id=value).first()
                if listing:
                    product = db.get(Product, listing.product_id)
                    db.delete(listing)
                    db.flush()
                    if product and str(product.sku or "").startswith("IMPORT-"):
                        db.delete(product)
            db.commit()
