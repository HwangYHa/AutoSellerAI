from __future__ import annotations

from app.integrations.marketplaces.adapters import (
    CoupangMarketplaceAdapter,
    SmartStoreMarketplaceAdapter,
)
from app.os.ports import ListingPublishCommand


class StatefulCoupangSandbox:
    def __init__(self):
        self.price = 15000
        self.stock = 3
        self.tracking = ""
        self.product_id = "CP-SANDBOX-1"

    def create_product(self, payload):
        self.price = int(payload.get("price", self.price))
        return {"data": {"sellerProductId": self.product_id}}

    def get_orders(self, hours_back=24, limit=100):
        return [{
            "orderId": "ORDER-C-1",
            "orderItemId": "ITEM-C-1",
            "sellerProductId": self.product_id,
            "trackingNumber": self.tracking,
        }][:limit]

    def get_current_price(self, external_product_id):
        return {"ok": external_product_id == self.product_id, "price": self.price}

    def update_price(self, external_product_id, price):
        if external_product_id != self.product_id:
            return {"ok": False, "error": "unknown product"}
        self.price = int(price)
        return {"ok": True, "price": self.price}

    def get_seller_product(self, external_product_id):
        return {"items": [{"vendorItemId": "VENDOR-C-1"}]}

    def update_vendor_item_stock(self, item_id, qty):
        self.stock = int(qty)
        return {"ok": True, "item_id": item_id, "qty": self.stock}

    def register_shipment(self, order_id, order_item_id, delivery_company, tracking_number):
        self.tracking = tracking_number
        return {"ok": True, "data": {"tracking": tracking_number}}


class StatefulSmartStoreSandbox:
    def __init__(self):
        self.price = 21000
        self.stock = 4
        self.tracking = ""
        self.origin_id = "NP-SANDBOX-1"
        self.channel_id = "CH-SANDBOX-1"

    def create_product(self, payload):
        self.price = int(payload.get("price", self.price))
        return {"originProductNo": self.origin_id, "channelProductNo": self.channel_id}

    def get_orders(self, from_date="", to_date="", pay_status="PAYMENT_DONE", limit=100):
        return [{
            "orderId": "ORDER-N-1",
            "productOrderId": "PO-N-1",
            "originProductNo": self.origin_id,
            "trackingNumber": self.tracking,
        }][:limit]

    def get_current_price(self, external_product_id):
        return {"ok": True, "price": self.price, "origin_product_no": self.origin_id}

    def update_price(self, external_product_id, price):
        self.price = int(price)
        return {"ok": True, "price": self.price, "origin_product_no": self.origin_id}

    def update_stock(self, external_product_id, channel_product_id, qty):
        self.stock = int(qty)
        return {"ok": True, "origin_product_no": self.origin_id, "stock": self.stock}

    def dispatch_product_order(self, product_order_id, delivery_company, tracking_number):
        self.tracking = tracking_number
        return {"ok": True, "data": {"product_order_id": product_order_id}}


def test_coupang_stateful_sandbox_lifecycle(monkeypatch):
    client = StatefulCoupangSandbox()
    monkeypatch.setattr(
        "app.integrations.marketplaces.adapters.get_coupang_uploader",
        lambda: client,
    )
    adapter = CoupangMarketplaceAdapter(account_key="sandbox")

    published = adapter.publish(
        ListingPublishCommand(
            product_id=1,
            platform="coupang",
            payload={"name": "sandbox", "price": 15000},
        )
    )
    assert published.ok and published.external_product_id == client.product_id

    assert adapter.update_price(client.product_id, 17900).ok
    assert adapter.get_current_price(client.product_id).price_krw == 17900

    assert adapter.update_stock(client.product_id, 8).ok
    assert client.stock == 8

    assert adapter.register_tracking("ORDER-C-1", "ITEM-C-1", "CJGLS", "C-TRACK-1").ok
    orders = adapter.collect_orders(hours_back=24, limit=10)
    assert orders[0]["trackingNumber"] == "C-TRACK-1"


def test_smartstore_stateful_sandbox_lifecycle(monkeypatch):
    client = StatefulSmartStoreSandbox()
    monkeypatch.setattr(
        "app.integrations.marketplaces.adapters.get_smartstore_uploader",
        lambda: client,
    )
    adapter = SmartStoreMarketplaceAdapter(account_key="sandbox")

    published = adapter.publish(
        ListingPublishCommand(
            product_id=2,
            platform="smartstore",
            payload={"name": "sandbox", "price": 21000},
        )
    )
    assert published.ok and published.external_product_id == client.origin_id

    assert adapter.update_price(client.channel_id, 23900).ok
    assert adapter.get_current_price(client.channel_id).price_krw == 23900

    assert adapter.update_stock(client.channel_id, 9, external_item_id=client.channel_id).ok
    assert client.stock == 9

    assert adapter.register_tracking("ORDER-N-1", "PO-N-1", "CJGLS", "N-TRACK-1").ok
    orders = adapter.collect_orders(hours_back=24, limit=10)
    assert orders[0]["trackingNumber"] == "N-TRACK-1"
