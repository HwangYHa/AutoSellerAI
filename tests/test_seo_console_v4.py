from __future__ import annotations

from app.os import seo_console


def test_seo_board_links_legacy_audit_to_os_product(monkeypatch):
    monkeypatch.setattr(
        seo_console.MarketSeoOptimizer,
        "latest_audits",
        staticmethod(lambda platform="", limit=300: [
            {
                "id": 7,
                "product_id": 31,
                "listing_id": 41,
                "platform": "coupang",
                "platform_product_id": "CP-41",
                "product_name": "테스트 상품",
                "quality_score": 62.0,
                "proposed_score": 88.0,
                "opportunity_score": 72.0,
                "priority_grade": "S",
                "classification": "SEO_STRUCTURE_FIRST",
                "classification_label": "상품정보/SEO 구조 우선 개선",
                "critical_count": 1,
                "warning_count": 2,
                "sales_protected": False,
                "status": "ANALYZED",
            }
        ]),
    )
    monkeypatch.setattr(
        seo_console,
        "_legacy_to_os",
        lambda tenant_id, ids: {
            31: {
                "legacy_product_id": 31,
                "os_product_id": 301,
                "sku": "SEO-301",
                "name": "테스트 상품",
            }
        },
    )

    board = seo_console.seo_board(1)

    assert board["ok"] is True
    assert board["metrics"]["grade_s"] == 1
    assert board["metrics"]["critical"] == 1
    assert board["items"][0]["os_product_id"] == 301
    assert board["items"][0]["sku"] == "SEO-301"
    assert board["marketplace_mutations_performed"] == 0


def test_seo_audit_maps_os_product_to_legacy_without_marketplace_write(monkeypatch):
    monkeypatch.setattr(seo_console, "_os_to_legacy_ids", lambda tenant_id, ids: {301: 31})

    captured = {}

    class FakeOptimizer:
        def audit_selected(self, *, platforms, product_ids, deep):
            captured.update(
                platforms=list(platforms),
                product_ids=list(product_ids or []),
                deep=deep,
            )
            return [{"product_id": 31, "platform": "coupang", "listing_id": 41}]

    monkeypatch.setattr(seo_console, "MarketSeoOptimizer", FakeOptimizer)

    result = seo_console.run_seo_audit(
        1,
        os_product_ids=[301],
        platforms=["coupang"],
        deep=True,
    )

    assert captured == {"platforms": ["coupang"], "product_ids": [31], "deep": True}
    assert result["items"][0]["os_product_id"] == 301
    assert result["marketplace_mutations_performed"] == 0
