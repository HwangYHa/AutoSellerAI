from pathlib import Path


def test_global_workbench_shell_is_mounted():
    layout = Path("web/app/layout.tsx").read_text(encoding="utf-8")
    topbar = Path("web/components/top-workbench-bar.tsx").read_text(encoding="utf-8")
    sidebar = Path("web/components/sidebar.tsx").read_text(encoding="utf-8")

    assert "TopWorkbenchBar" in layout
    assert "판매자센터" in topbar
    assert "퀵등록" in topbar
    assert "퀵수집" in topbar
    assert "globalWorkbenchSearch" in topbar
    assert "quickPopover" in topbar
    assert "primaryRail" in sidebar
    assert "secondaryRail" in sidebar
    assert 'href: "/settings"' in sidebar


def test_environment_settings_workspace_covers_core_domains():
    page = Path("web/app/settings/page.tsx").read_text(encoding="utf-8")
    for section in ["일반 설정", "주문", "재고", "상품", "시스템 설정"]:
        assert section in page
    assert "개인 전용 권한" in page
    assert "외부 변경 보호" in page
    assert "상품 SEO 진단" in page


def test_account_and_integration_management_are_dense_workspaces():
    account = Path("web/app/account/page.tsx").read_text(encoding="utf-8")
    integrations = Path("web/app/integrations/page.tsx").read_text(encoding="utf-8")

    assert "내 정보 관리" in account
    assert "회사 정보 관리" in account
    assert "사용자 관리" in account
    assert "쇼핑몰 계정 관리" in integrations
    for capability in ["상품등록", "상품수정", "주문수집", "가격", "재고", "송장"]:
        assert capability in integrations


def test_core_grids_expose_contextual_operations_actions():
    products = Path("web/app/products/product-workspace.tsx").read_text(encoding="utf-8")
    orders = Path("web/app/orders/order-workspace.tsx").read_text(encoding="utf-8")
    pricing = Path("web/app/pricing/pricing-workspace.tsx").read_text(encoding="utf-8")
    automation = Path("web/app/automation/page.tsx").read_text(encoding="utf-8")

    assert "gridActionToolbar" in products
    assert "상품 매핑" in products
    assert "주문 동기화" in orders
    assert "누락 주문 가져오기" not in orders
    assert "발주·배송" in orders
    assert "가격 승인" in pricing
    assert "schedulerQuickGrid" in automation


def test_workbench_css_keeps_dense_tables_and_tabs():
    css = Path("web/app/globals.css").read_text(encoding="utf-8")

    for token in [
        ".topWorkbenchBar",
        ".workspaceTabs",
        ".globalWorkbenchSearch",
        ".primaryRail",
        ".secondaryRail",
        ".quickPopoverPanel",
        ".gridActionToolbar",
        ".settingsRows",
        ".schedulerQuickGrid",
    ]:
        assert token in css
