from __future__ import annotations

from datetime import datetime
from uuid import uuid4

import pytest

from app.db import PlatformOrder, get_db
from app.pipeline import collect_platform_orders
from app.services.data_graph import MarketplaceIdentity, ensure_data_graph_schema


class _FakeCoupang:
    def __init__(self, rows=None, error: Exception | None = None):
        self.rows = list(rows or [])
        self.error = error
        self.strict_seen = None

    def get_orders(self, status="ACCEPT", hours_back=2, limit=100, *, raise_on_error=False):
        self.strict_seen = bool(raise_on_error)
        if self.error:
            raise self.error
        return list(self.rows)


class _FakeSmartStore:
    def __init__(self, rows=None, error: Exception | None = None):
        self.rows = list(rows or [])
        self.error = error
        self.strict_seen = None

    def get_orders(
        self,
        from_date="",
        to_date="",
        pay_status="PAYMENT_DONE",
        limit=100,
        *,
        raise_on_error=False,
    ):
        self.strict_seen = bool(raise_on_error)
        if self.error:
            raise self.error
        return list(self.rows)


def test_order_collection_resolves_coupang_vendor_identity_and_preserves_order_time(monkeypatch):
    ensure_data_graph_schema()
    token = uuid4().hex
    vendor_item_id = f"V-{token}"
    order_item_id = f"I-{token}"
    external_order_id = f"O-{token}"
    product_id = 8_000_000 + int(token[:5], 16)

    identity = MarketplaceIdentity(
        product_id=product_id,
        listing_id=None,
        platform="coupang",
        identity_type="vendor_item_id",
        identity_value=vendor_item_id,
    )
    with get_db() as db:
        db.add(identity)
        db.commit()
        db.refresh(identity)
        identity_id = int(identity.id)

    coupang = _FakeCoupang([{
        "orderId": external_order_id,
        "orderItemId": order_item_id,
        "vendorItemId": vendor_item_id,
        "productName": "identity test",
        "quantity": 2,
        "salesPrice": 12900,
        "buyerName": "",
        "receiverName": "",
        "receiverAddr": "",
        "receiverPhone": "",
        "shippingMessage": "",
        "orderedAt": "2026-12-15T20:00:00+09:00",
    }])
    smartstore = _FakeSmartStore()

    monkeypatch.setattr("app.platforms.coupang.get_coupang_uploader", lambda: coupang)
    monkeypatch.setattr("app.platforms.smartstore.get_smartstore_uploader", lambda: smartstore)

    try:
        result = collect_platform_orders(hours_back=2, raise_on_error=True)

        assert result["errors"] == []
        assert result["coupang"]["collected"] == 1
        assert result["coupang"]["new"] == 1
        assert result["total_new"] == 1
        assert coupang.strict_seen is True
        assert smartstore.strict_seen is True

        with get_db() as db:
            row = db.query(PlatformOrder).filter_by(
                platform="coupang",
                platform_item_id=order_item_id,
            ).first()
            assert row is not None
            assert row.product_id == product_id
            assert row.platform_order_id == external_order_id
            assert row.quantity == 2
            assert row.ordered_at == datetime(2026, 12, 15, 11, 0, 0)
            platform_order_id = int(row.id)
    finally:
        with get_db() as db:
            row = db.query(PlatformOrder).filter_by(
                platform="coupang",
                platform_item_id=order_item_id,
            ).first()
            if row:
                db.delete(row)
            identity = db.get(MarketplaceIdentity, identity_id)
            if identity:
                db.delete(identity)
            db.commit()


def test_strict_order_collection_raises_after_platform_read_failure(monkeypatch):
    coupang = _FakeCoupang(error=ValueError("HTTP 503 upstream unavailable"))
    smartstore = _FakeSmartStore()

    monkeypatch.setattr("app.platforms.coupang.get_coupang_uploader", lambda: coupang)
    monkeypatch.setattr("app.platforms.smartstore.get_smartstore_uploader", lambda: smartstore)

    with pytest.raises(RuntimeError) as exc:
        collect_platform_orders(hours_back=2, raise_on_error=True)

    assert "coupang" in str(exc.value)
    assert "HTTP 503" in str(exc.value)
    assert coupang.strict_seen is True
    assert smartstore.strict_seen is True


def test_non_strict_order_collection_keeps_legacy_fail_soft_contract(monkeypatch):
    coupang = _FakeCoupang(error=ValueError("temporary failure"))
    smartstore = _FakeSmartStore()

    monkeypatch.setattr("app.platforms.coupang.get_coupang_uploader", lambda: coupang)
    monkeypatch.setattr("app.platforms.smartstore.get_smartstore_uploader", lambda: smartstore)

    result = collect_platform_orders(hours_back=2)

    assert result["total_new"] == 0
    assert result["errors"]
    assert coupang.strict_seen is False


def test_scheduled_order_sync_enables_strict_marketplace_reads(monkeypatch):
    from app.os import tasks as task_module

    calls = {}

    def fake_collect_platform_orders(*, hours_back, raise_on_error=False, channels=None):
        calls["hours_back"] = hours_back
        calls["raise_on_error"] = raise_on_error
        calls["channels"] = channels
        return {"coupang": {"collected": 0, "new": 0}, "smartstore": {"collected": 0, "new": 0}, "total_new": 0, "errors": []}

    monkeypatch.setattr("app.pipeline.collect_platform_orders", fake_collect_platform_orders)
    monkeypatch.setattr(
        "app.services.data_graph.reconcile_data_graph",
        lambda fetch_remote_identities=False: {"ok": True, "fetch_remote_identities": fetch_remote_identities},
    )
    monkeypatch.setattr("app.os.bridge.migrate_legacy_to_os", lambda: {"ok": True})

    fn = task_module._task_callable("order_sync")
    result = fn({"hours": 24, "channels": ["coupang", "smartstore"]})

    assert calls == {"hours_back": 24, "raise_on_error": True, "channels": ["coupang", "smartstore"]}
    assert result["orders"]["total_new"] == 0
    assert result["legacy_graph"]["fetch_remote_identities"] is False


def test_smartstore_list_sync_uses_channel_product_identity_and_stores_only_once(monkeypatch):
    from types import SimpleNamespace

    from app.db import init_db

    init_db()
    ensure_data_graph_schema()
    token = uuid4().int
    item_no, order_no = str(token)[:17], str(token)[-17:]
    channel_no = str(token)[-12:]
    product_id = 9_000_000 + token % 1000000
    legacy_order = {
        "productOrderId": item_no, "orderId": order_no, "status": "PAYED",
        "channelProductNo": channel_no, "originProductNo": "unknown",
        "quantity": 1, "unitPrice": 13940, "orderedAt": "2026-12-19T11:16:55+09:00",
    }
    client = SimpleNamespace(get_orders=lambda **_: [legacy_order])
    monkeypatch.setattr("app.platforms.smartstore.get_smartstore_uploader", lambda: client)

    with get_db() as db:
        identity = MarketplaceIdentity(
            platform="smartstore", identity_type="channel_product_no",
            identity_value=channel_no, product_id=product_id,
        )
        db.add(identity)
        db.commit()
        identity_id = identity.id
    try:
        assert collect_platform_orders(channels=["smartstore"])["smartstore"]["new"] == 1
        assert collect_platform_orders(channels=["smartstore"])["smartstore"]["new"] == 0
        with get_db() as db:
            stored = db.query(PlatformOrder).filter_by(platform="smartstore", platform_item_id=item_no).one()
            assert stored.product_id == product_id
            assert stored.vendor_item_id == channel_no
            assert stored.unit_price == 13940
            assert stored.ordered_at == datetime(2026, 12, 19, 2, 16, 55)
        legacy_order["claimStatus"] = "CANCEL_REQUEST"
        assert collect_platform_orders(channels=["smartstore"])["smartstore"]["requires_review"] == 1
        with get_db() as db:
            stored = db.query(PlatformOrder).filter_by(platform="smartstore", platform_item_id=item_no).one()
            assert stored.status == "market_review"
        legacy_order["claimStatus"] = ""
        legacy_order["status"] = "DELIVERING"
        assert collect_platform_orders(channels=["smartstore"])["smartstore"]["new"] == 0
        with get_db() as db:
            assert db.query(PlatformOrder).filter_by(platform="smartstore", platform_item_id=item_no).one().status == "shipped"

    finally:
        with get_db() as db:
            db.query(PlatformOrder).filter_by(platform="smartstore", platform_item_id=item_no).delete()
            db.delete(db.get(MarketplaceIdentity, identity_id))
            db.commit()
