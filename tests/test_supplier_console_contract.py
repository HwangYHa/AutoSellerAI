from __future__ import annotations

from types import SimpleNamespace

from app.os.supplier_sync import _offer_facts
from app.os.api_v4 import router


def test_supplier_refresh_tracks_commercial_and_option_lifecycle_facts():
    offer = SimpleNamespace(
        supply_price_krw=11000, shipping_fee_krw=None,
        stock_qty=0, moq=1, lead_time_days=2, status="active",
    )
    assert _offer_facts(offer) == {
        "supply_price_krw": 11000,
        "shipping_fee_krw": None,
        "stock_qty": 0,
        "moq": 1,
        "lead_time_days": 2,
        "status": "active",
    }


def test_supplier_read_only_inspection_routes_exist():
    paths = {route.path for route in router.routes}
    assert "/api/v4/product-mapping/live-audit" in paths
    assert "/api/v4/product-mapping/sync-history" in paths
