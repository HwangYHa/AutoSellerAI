from pathlib import Path


def test_nextjs_social_and_legacy_tool_hubs_exist():
    social = Path("web/app/social/page.tsx").read_text(encoding="utf-8")
    tools = Path("web/app/tools/page.tsx").read_text(encoding="utf-8")
    sidebar = Path("web/components/sidebar.tsx").read_text(encoding="utf-8")

    assert "Threads 판매 운영" in social
    assert "구매 가능 고객" in social
    assert "자동화 규칙" in social
    assert "캠페인 → 주문 연결 이력" in social

    assert "콘텐츠·판매 도구" in tools
    assert "상품 소싱" in tools
    assert "AI 캠페인 디렉터" in tools
    assert "AI 인물 이미지 스튜디오" in tools

    assert 'href: "/social"' in sidebar
    assert 'href: "/tools"' in sidebar
