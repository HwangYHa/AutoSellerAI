"""UI contract for the PlayAuto-inspired MercantOS operator workbench.

Runs without node/npm and guards required routes and stable server actions.
"""
from pathlib import Path


def read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def test_original_backend_and_marketplace_actions_remain_intact():
    orders = read("web/app/orders/order-workspace.tsx")
    products = read("web/app/products/product-workspace.tsx")
    assert 'collectMarketplaceOrders' in orders
    assert 'bulkHoldOrders' in orders
    assert 'reconcileOrderMappings' in orders
    assert 'createBulkPriceProposals' in products


def test_workbench_has_task_tabs_and_nav_icons():
    bar = read("web/components/top-workbench-bar.tsx")
    sidebar = read("web/components/sidebar.tsx")
    assert 'sessionStorage' in bar
    assert 'closeTab' in bar
    assert 'operatorTabShell' in bar
    assert 'operatorPrimaryRail' in sidebar
    assert 'usePathname' in sidebar


def test_dense_workspaces_keep_real_tables_and_client_filters():
    for path in (
        "web/app/orders/order-workspace.tsx",
        "web/app/products/product-workspace.tsx",
        "web/app/inventory/inventory-workspace.tsx",
        "web/app/settlement/page.tsx",
    ):
        code = read(path)
        assert 'operatorWorkspaceGrid' in code
        assert 'workspaceToolbar' in code
        assert '<table>' in code


def test_light_workbench_applies_last_and_keeps_mobile_cards():
    layout = read("web/app/layout.tsx")
    assert layout.index('playauto-workbench.css') > layout.index('mobile-enhancements.css')
    assert layout.index('operator-layout.css') > layout.index('playauto-workbench.css')
    theme = read("web/app/playauto-workbench.css")
    assert 'color-scheme: light' in theme
    assert '--operator-navy' in theme
    assert 'tableWrap th' in theme
    assert 'operatorSecondaryRail' in theme
    assert Path('web/components/mobile-workspace-cards.tsx').exists()


def test_owner_operator_manual_describes_navigation():
    manual = read("web/app/help/page.tsx")
    assert 'PlayAuto형 운영 콘솔' in manual
    assert 'SKU 매칭' in manual


def test_tablet_keeps_sidebar_as_rail_instead_of_old_block_layout():
    theme = read("web/app/playauto-workbench.css")
    assert "@media (min-width:761px) and (max-width:900px)" in theme
    assert ".appFrame { display:grid!important;" in theme
