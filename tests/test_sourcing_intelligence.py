from __future__ import annotations

from app.os import sourcing_intelligence as sourcing
from app.suppliers.base import NormalizedProduct


def test_sourcing_intelligence_combines_market_and_supplier_signals(monkeypatch):
    monkeypatch.setattr(
        sourcing,
        "list_registered",
        lambda: [
            {"supplier_id": "onchannel", "display_name": "온채널", "available": True},
            {"supplier_id": "ownerclan", "display_name": "오너클랜", "available": True},
        ],
    )
    monkeypatch.setattr(
        sourcing,
        "search_all",
        lambda *args, **kwargs: [
            NormalizedProduct(
                supplier_id="onchannel",
                raw_id="A-1",
                raw_url="https://example.test/a",
                name="차량용 무선 청소기",
                supply_price=10000,
                shipping_fee=3000,
                stock=50,
                moq=1,
                supplier_reliability=0.9,
                fulfillment_rate=0.95,
                stockout_rate=0.05,
            ),
            NormalizedProduct(
                supplier_id="ownerclan",
                raw_id="B-1",
                raw_url="https://example.test/b",
                name="차량용 무선 청소기 프리미엄",
                supply_price=14000,
                shipping_fee=3000,
                stock=5,
                moq=1,
                supplier_reliability=0.8,
                fulfillment_rate=0.85,
                stockout_rate=0.1,
            ),
        ],
    )
    monkeypatch.setattr(
        sourcing,
        "_trend_signal",
        lambda keyword: {
            "configured": True,
            "available": True,
            "trend_score": 75.0,
            "recent_ratio": 80.0,
            "momentum_pct": 12.0,
            "points": [],
        },
    )
    monkeypatch.setattr(
        sourcing,
        "_keyword_signal",
        lambda keyword: {
            "configured": True,
            "available": True,
            "demand_score": 82.0,
            "competition_penalty": 12,
            "monthly_total": 23000,
            "related_keywords": [],
        },
    )

    result = sourcing.sourcing_intelligence("차량용 청소기")

    assert result["ok"] is True
    assert result["supplier_result_count"] == 2
    assert result["market"]["signals_available"] == 2
    assert result["market"]["score"] > 0
    assert result["items"][0]["sourcing_score"] >= result["items"][1]["sourcing_score"]
    assert result["items"][0]["landed_cost_krw"] == 13000
    assert result["marketplace_mutations_performed"] == 0
    assert result["supplier_mutations_performed"] == 0
    assert len(result["measurement"]) == 3


def test_sourcing_intelligence_operates_without_naver_credentials(monkeypatch):
    monkeypatch.setattr(
        sourcing,
        "list_registered",
        lambda: [{"supplier_id": "onchannel", "display_name": "온채널", "available": True}],
    )
    monkeypatch.setattr(sourcing, "search_all", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        sourcing,
        "_trend_signal",
        lambda keyword: {"configured": False, "available": False, "points": [], "error": "미설정"},
    )
    monkeypatch.setattr(
        sourcing,
        "_keyword_signal",
        lambda keyword: {"configured": False, "available": False, "related_keywords": [], "error": "미설정"},
    )

    result = sourcing.sourcing_intelligence("캠핑 랜턴")

    assert result["ok"] is True
    assert result["market"]["score"] == 0
    assert result["supplier_result_count"] == 0
    assert result["naver_trend"]["available"] is False
    assert result["naver_keyword"]["available"] is False


def test_searchad_count_parser_handles_less_than_ten_marker():
    assert sourcing._safe_int("< 10") == 0
    assert sourcing._safe_int("<10") == 10
    assert sourcing._safe_int("1,230") == 1230
