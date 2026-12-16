from app.os import sourcing_intelligence as service
from app.suppliers.base import NormalizedProduct


def test_sourcing_intelligence_combines_demand_and_supplier_signals(monkeypatch):
    monkeypatch.setattr(
        service,
        "search_all",
        lambda *args, **kwargs: [
            NormalizedProduct(
                supplier_id="onchannel",
                raw_id="A-1",
                raw_url="https://example.test/a-1",
                name="테스트 캠핑 랜턴",
                supply_price=12000,
                shipping_fee=3000,
                stock=25,
                moq=1,
                supplier_reliability=0.9,
                fulfillment_rate=0.95,
                stockout_rate=0.05,
            )
        ],
    )
    monkeypatch.setattr(
        service,
        "_datalab",
        lambda keyword, days=365: {
            "available": True,
            "configured": True,
            "source": "NAVER API HUB 검색어 트렌드",
            "recent_average": 72.0,
            "momentum": 8.0,
            "current_season_fit": 84.0,
            "seasonality_strength": 31.0,
            "seasonality_label": "보통",
            "peak_period": "2026-11-01",
            "series": [],
        },
    )
    monkeypatch.setattr(
        service,
        "_searchads_keyword_tool",
        lambda keyword: {
            "available": True,
            "configured": True,
            "source": "NAVER 검색광고 키워드 도구",
            "monthly_pc": 1000,
            "monthly_mobile": 9000,
            "monthly_total": 10000,
            "competition": "중간",
            "related": [],
        },
    )
    monkeypatch.setattr(
        service,
        "provider_status",
        lambda: {
            "naver_datalab": {"configured": True},
            "naver_searchads": {"configured": True},
            "suppliers": [],
            "suppliers_configured": 1,
        },
    )

    result = service.search_sourcing_intelligence("캠핑 랜턴")

    assert result["ok"] is True
    assert result["keyword"] == "캠핑 랜턴"
    assert result["keyword_tool"]["monthly_total"] == 10000
    assert result["score"]["score"] > 0
    assert result["score"]["seasonality_score"] == 84.0
    assert result["score"]["competition_score"] == 65.0
    assert result["score"]["recommendation"] in {"우선 소싱 검토", "조건부 테스트 소싱", "관찰 후보"}
    assert result["items"][0]["supplier_id"] == "onchannel"
    assert result["items"][0]["suggested_sale_price"] > 15000
    assert result["items"][0]["estimated_contribution_krw"] > 0
    assert result["items"][0]["estimated_margin_rate"] > 0
    assert result["items"][0]["sourcing_score"] > 0
    assert result["marketplace_mutations_performed"] == 0
    assert result["supplier_mutations_performed"] == 0


def test_sourcing_intelligence_requires_keyword():
    try:
        service.search_sourcing_intelligence("   ")
    except ValueError as exc:
        assert "검색어" in str(exc)
    else:
        raise AssertionError("blank keyword must be rejected")


def test_competition_score_rewards_lower_ad_competition():
    assert service._competition_score("낮음") > service._competition_score("중간")
    assert service._competition_score("중간") > service._competition_score("높음")
