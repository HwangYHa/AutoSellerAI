from pathlib import Path


def test_content_tools_are_exposed_in_nextjs_sidebar():
    sidebar = Path("web/components/sidebar.tsx").read_text(encoding="utf-8")
    assert 'href: "/growth"' in sidebar
    assert 'href: "/image-studio"' in sidebar
    assert 'href: "/threads"' in sidebar
    assert 'label: "문의"' in sidebar
    assert 'label: "상품"' in sidebar
    assert 'label: "통계"' in sidebar


def test_image_studio_page_uses_existing_seller_v3_api():
    page = Path("web/app/image-studio/page.tsx").read_text(encoding="utf-8")
    actions = Path("web/app/image-studio/actions.ts").read_text(encoding="utf-8")
    route = Path("web/app/api/image-studio/[generationId]/[imageIndex]/route.ts").read_text(encoding="utf-8")
    assert 'sellerV3Get<ImageStudioHealth>("/image-studio/health")' in page
    assert 'sellerV3Get<ImageStudioCatalog>("/image-studio/catalog")' in page
    assert 'sellerV3Write' in actions
    assert '"/image-studio/generations"' in actions
    assert "/api/v3/image-studio/generations/" in route


def test_threads_page_uses_social_api_and_returns_oauth_to_nextjs():
    page = Path("web/app/threads/page.tsx").read_text(encoding="utf-8")
    actions = Path("web/app/threads/actions.ts").read_text(encoding="utf-8")
    compose = Path("docker-compose.yml").read_text(encoding="utf-8")
    assert '"/api/v1/threads/comments?limit=50"' in page
    assert '"/api/v1/threads/leads?min_score=0.7&limit=50"' in page
    assert '"/api/v1/threads/schedules?limit=100"' in page
    assert '"/api/v1/attribution?limit=200"' in page
    assert '"/api/v1/threads/oauth/start"' in actions
    assert "SOCIAL_API_INTERNAL_URL: http://social-api:8000" in compose
    assert "THREADS_OAUTH_SUCCESS_URL: http://127.0.0.1:3000/threads" in compose


def test_growth_hub_connects_campaign_director_and_detail_generation():
    page = Path("web/app/growth/page.tsx").read_text(encoding="utf-8")
    actions = Path("web/app/growth/actions.ts").read_text(encoding="utf-8")
    assert "캠페인 자동 준비" in page
    assert "AI 상세이미지" in page
    assert "/director/prepare" in actions
    assert "/detail-generation" in actions
    assert "/threads-drafts" in actions


def test_overview_exposes_migrated_operations_hub():
    page = Path("web/app/page.tsx").read_text(encoding="utf-8")
    for href in ["/sourcing", "/seo", "/image-studio", "/growth", "/threads", "/orders", "/ai"]:
        assert f'"{href}"' in page
    assert "운영 도구 허브" in page
