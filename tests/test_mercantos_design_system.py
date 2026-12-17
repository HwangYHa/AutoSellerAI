from pathlib import Path


def test_mercantos_brand_is_consistent_in_primary_ui():
    paths = [
        "web/app/layout.tsx",
        "web/components/sidebar.tsx",
        "web/components/top-workbench-bar.tsx",
        "web/app/login/page.tsx",
        "web/app/account/page.tsx",
        "web/app/settings/page.tsx",
        "web/app/page.tsx",
    ]
    combined = "\n".join(Path(path).read_text(encoding="utf-8") for path in paths)

    brand = Path("web/lib/brand.ts").read_text(encoding="utf-8")
    layout = Path("web/app/layout.tsx").read_text(encoding="utf-8")
    sidebar = Path("web/components/sidebar.tsx").read_text(encoding="utf-8")

    assert 'PRODUCT_NAME = "MercantOS"' in brand
    assert 'PRODUCT_TAGLINE = "AI Commerce Operations"' in brand
    assert "PRODUCT_TITLE" in layout
    assert "PRODUCT_NAME" in sidebar
    assert "AutoSellerAI Commerce OS" not in combined


def test_mercantos_favicon_exists_and_uses_brand_palette():
    icon = Path("web/app/icon.svg").read_text(encoding="utf-8")

    assert 'viewBox="0 0 64 64"' in icon
    assert "#42D3A1" in icon
    assert "#071018" in icon


def test_unified_design_system_tokens_and_components_are_present():
    css = Path("web/app/globals.css").read_text(encoding="utf-8")

    for token in [
        "--bg: #071018",
        "--surface: #0c151f",
        "--accent: #42d3a1",
        "--danger: #ff6f7d",
        "--control-h: 32px",
        "MercantOS Unified Design System",
    ]:
        assert token in css

    for selector in [
        ".primaryRailItemActive",
        ".workspaceTabActive",
        ".quickRegister",
        ".quickCollect",
        ".metricCard",
        ".tablePanel",
        ".statePill",
        ".riskPill",
        ".settingsRows",
    ]:
        assert selector in css


def test_quick_actions_share_primary_brand_treatment():
    css = Path("web/app/globals.css").read_text(encoding="utf-8")
    assert ".quickRegister,\n.quickCollect" in css or ".quickRegister,\r\n.quickCollect" in css
