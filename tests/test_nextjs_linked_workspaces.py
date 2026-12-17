from pathlib import Path


def test_nextjs_sidebar_and_workspaces_are_linked():
    sidebar = Path("web/components/sidebar.tsx").read_text(encoding="utf-8")
    products = Path("web/app/products/page.tsx").read_text(encoding="utf-8")
    orders = Path("web/app/orders/page.tsx").read_text(encoding="utf-8")
    settlement = Path("web/app/settlement/page.tsx").read_text(encoding="utf-8")

    assert 'href: "/sourcing"' in sidebar
    assert 'href: "/seo"' in sidebar
    assert 'href: "/growth"' in sidebar
    assert "/seo?product_id=" in products
    assert "/settlement?keyword=" in orders
    assert "/products?selected=" in orders
    assert "/orders?selected=" in settlement
    assert "/products?selected=" in settlement


def test_sourcing_page_documents_measurement_basis():
    source = Path("web/app/sourcing/page.tsx").read_text(encoding="utf-8")
    assert "네이버 데이터랩" in source
    assert "조회 기간 내 최고 검색 관심도를 100으로 둔 상대값" in source
    assert "네이버 검색광고 키워드 도구" in source
    assert "월간 PC/모바일 검색수 · 연관 키워드 · 경쟁도" in source
    assert "광고 경쟁도" in source
