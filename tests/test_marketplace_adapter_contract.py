from __future__ import annotations

from app.integrations.marketplaces.adapters import (
    CoupangMarketplaceAdapter,
    SmartStoreMarketplaceAdapter,
)
from app.os.ports import ListingPublishCommand


class _CoupangClient:
    def create_product(self, payload):
        return {"data": {"sellerProductId": "CP-123"}, "raw": {"payload": payload}}

    def get_orders(self, hours_back=24, limit=100):
        return [{"orderId": "O-1", "orderItemId": "I-1"}]

    def get_current_price(self, external_product_id):
        return {"ok": True, "price": 19900}

    def update_price(self, external_product_id, price):
        return {"ok": True, "price": price}

    def get_seller_product(self, external_product_id):
        return {"items": [{"vendorItemId": "V-1"}, {"vendorItemId": "V-2"}]}

    def update_vendor_item_stock(self, item_id, qty):
        return {"ok": True, "item_id": item_id, "qty": qty}

    def register_shipment(self, order_id, order_item_id, delivery_company, tracking_number):
        return {"ok": True, "data": {"tracking": tracking_number}}


class _SmartStoreClient:
    def create_product(self, payload):
        return {"originProductNo": "NP-123", "channelProductNo": "CH-123"}

    def get_orders(self, from_date="", to_date="", pay_status="PAYMENT_DONE", limit=100):
        return [{"orderId": "N-1", "productOrderId": "PO-1"}]

    def get_current_price(self, external_product_id):
        return {"ok": True, "price": 29900, "origin_product_no": "NP-123"}

    def update_price(self, external_product_id, price):
        return {"ok": True, "price": price, "origin_product_no": "NP-123"}

    def update_stock(self, external_product_id, channel_product_id, qty):
        return {"ok": True, "origin_product_no": "NP-123"}

    def dispatch_product_order(self, product_order_id, delivery_company, tracking_number):
        return {"ok": True, "data": {"product_order_id": product_order_id}}


def test_coupang_adapter_normalizes_marketplace_contract(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.marketplaces.adapters.get_coupang_uploader",
        lambda: _CoupangClient(),
    )
    adapter = CoupangMarketplaceAdapter()
    published = adapter.publish(
        ListingPublishCommand(product_id=1, platform="coupang", payload={"name": "test"})
    )
    assert published.ok is True
    assert published.external_product_id == "CP-123"
    assert adapter.get_current_price("CP-123").price_krw == 19900
    assert adapter.update_price("CP-123", 20900).ok is True
    stock = adapter.update_stock("CP-123", 7)
    assert stock.ok is True
    assert len(stock.raw["items"]) == 2
    assert adapter.register_tracking("O-1", "I-1", "CJGLS", "123456").ok is True
    assert adapter.collect_orders(hours_back=48, limit=10)[0]["orderId"] == "O-1"


def test_smartstore_adapter_normalizes_marketplace_contract(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.marketplaces.adapters.get_smartstore_uploader",
        lambda: _SmartStoreClient(),
    )
    adapter = SmartStoreMarketplaceAdapter()
    published = adapter.publish(
        ListingPublishCommand(product_id=1, platform="smartstore", payload={"name": "test"})
    )
    assert published.ok is True
    assert published.external_product_id == "NP-123"
    price = adapter.get_current_price("CH-123")
    assert price.price_krw == 29900
    assert price.canonical_product_id == "NP-123"
    updated = adapter.update_price("CH-123", 31900)
    assert updated.ok is True
    assert updated.canonical_product_id == "NP-123"
    assert adapter.update_stock("CH-123", 5, external_item_id="CH-123").ok is True
    assert adapter.register_tracking("N-1", "PO-1", "CJGLS", "654321").ok is True
    assert adapter.collect_orders(hours_back=24, limit=10)[0]["orderId"] == "N-1"
