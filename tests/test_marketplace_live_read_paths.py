from __future__ import annotations

from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import app.platforms.smartstore as smartstore_module
from app.platforms.coupang import CoupangUploader
from app.platforms.smartstore import SmartStoreUploader


class _Response:
    def __init__(self, status_code: int, payload=None, text: str = ""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


def test_smartstore_order_collection_uses_current_seller_endpoint(monkeypatch):
    client = object.__new__(SmartStoreUploader)
    client._ensure_token = lambda: None
    client._headers = lambda: {"Authorization": "Bearer test"}

    captured = {}

    def fake_get(url, *, params, headers, timeout):
        captured["url"] = url
        captured["params"] = params
        return _Response(
            200,
            {
                "data": {
                    "contents": [
                        {
                            "productOrderId": "PO-1",
                            "content": {
                                "order": {
                                    "orderId": "O-1",
                                    "ordererName": "구매자",
                                    "paymentDate": "2026-12-15T18:00:00.000+09:00",
                                },
                                "productOrder": {
                                    "productOrderId": "PO-1",
                                    "originalProductId": "OP-1",
                                    "productName": "테스트 상품",
                                    "quantity": 2,
                                    "unitPrice": 10000,
                                    "productOrderStatus": "PAYED",
                                    "shippingMemo": "문 앞",
                                    "shippingAddress": {
                                        "name": "수령인",
                                        "baseAddress": "부산광역시",
                                        "detailedAddress": "상세주소",
                                        "tel1": "010-0000-0000",
                                    },
                                },
                            },
                        }
                    ]
                }
            },
        )

    monkeypatch.setattr(smartstore_module.httpx, "get", fake_get)

    rows = client.get_orders(
        from_date="2026-12-14T19:00:00.000+09:00",
        to_date="2026-12-15T19:00:00.000+09:00",
        limit=1,
        raise_on_error=True,
    )

    assert captured["url"].endswith("/v1/pay-order/seller/product-orders")
    assert captured["params"]["rangeType"] == "PAYED_DATETIME"
    assert captured["params"]["pageSize"] == 1
    assert rows[0]["orderId"] == "O-1"
    assert rows[0]["productOrderId"] == "PO-1"
    assert rows[0]["originProductNo"] == "OP-1"
    assert rows[0]["status"] == "PAYED"


def test_smartstore_strict_order_probe_raises_on_http_error(monkeypatch):
    client = object.__new__(SmartStoreUploader)
    client._ensure_token = lambda: None
    client._headers = lambda: {"Authorization": "Bearer test"}

    monkeypatch.setattr(
        smartstore_module.httpx,
        "get",
        lambda *args, **kwargs: _Response(
            404,
            text='{"code":"GW.NOT_FOUND","message":"not found"}',
        ),
    )

    try:
        client.get_orders(
            from_date="2026-12-14T19:00:00.000+09:00",
            to_date="2026-12-15T19:00:00.000+09:00",
            limit=1,
            raise_on_error=True,
        )
        assert False, "strict credential probe must raise"
    except ValueError as exc:
        assert "HTTP 404" in str(exc)


def test_coupang_strict_order_probe_raises_on_invalid_signature():
    client = object.__new__(CoupangUploader)
    client._vendor_id = "A00000001"
    client._get = lambda path: _Response(
        401,
        text='{"code":"ERROR","message":"Invalid signature."}',
    )

    try:
        client.get_orders(hours_back=24, limit=1, raise_on_error=True)
        assert False, "strict credential probe must raise"
    except ValueError as exc:
        assert "HTTP 401" in str(exc)
        assert "Invalid signature" in str(exc)


def test_smartstore_dispatch_uses_current_seller_endpoint(monkeypatch):
    client = object.__new__(SmartStoreUploader)
    client._ensure_token = lambda: None
    client._headers = lambda: {"Authorization": "Bearer test"}

    captured = {}

    def fake_post(url, *, headers, json, timeout):
        captured["url"] = url
        captured["body"] = json
        return _Response(200, {"ok": True})

    monkeypatch.setattr(smartstore_module.httpx, "post", fake_post)

    result = client.dispatch_product_order("PO-1", "CJGLS", "1234567890")

    assert result["ok"] is True
    assert captured["url"].endswith("/v1/pay-order/seller/product-orders/dispatch")
    assert captured["body"]["dispatchProductOrders"][0]["deliveryMethod"] == "DELIVERY"


def test_coupang_order_collection_uses_v5_minute_query():
    client = object.__new__(CoupangUploader)
    client._vendor_id = "A00000001"
    captured = {}

    def fake_get(path):
        captured["path"] = path
        return _Response(200, {"data": []})

    client._get = fake_get

    rows = client.get_orders(hours_back=24, limit=1, raise_on_error=True)

    parsed = urlparse(captured["path"])
    query = parse_qs(parsed.query)

    assert parsed.path == "/v2/providers/openapi/apis/api/v5/vendors/A00000001/ordersheets"
    assert query["searchType"] == ["timeFrame"]
    assert query["status"] == ["ACCEPT"]
    assert query["createdAtFrom"][0].endswith("+09:00")
    assert query["createdAtTo"][0].endswith("+09:00")
    assert "T" in query["createdAtFrom"][0]
    assert "T" in query["createdAtTo"][0]
    assert "perPage" not in query

    from datetime import datetime
    start = datetime.fromisoformat(query["createdAtFrom"][0])
    end = datetime.fromisoformat(query["createdAtTo"][0])
    assert (end - start).total_seconds() == (23 * 60 + 59) * 60

    assert rows == []
