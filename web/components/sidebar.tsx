"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { PRODUCT_NAME, PRODUCT_TAGLINE } from "@/lib/brand";

type NavItem = {
  label: string;
  href: string;
};

type NavGroup = {
  icon: string;
  label: string;
  href?: string;
  items?: NavItem[];
};

const groups: NavGroup[] = [
  { icon: "⌂", label: "홈", href: "/" },
  { icon: "▣", label: "모바일", href: "/mobile" },
  {
    icon: "🛒",
    label: "주문",
    items: [
      { label: "주문 현황", href: "/orders" },
      { label: "발주·배송", href: "/fulfillment" },
    ],
  },
  {
    icon: "💬",
    label: "문의",
    items: [
      { label: "Threads 운영센터", href: "/threads" },
    ],
  },
  { icon: "📦", label: "재고", href: "/inventory" },
  {
    icon: "🏷",
    label: "상품",
    items: [
      { label: "상품 소싱", href: "/sourcing" },
      { label: "통합 상품", href: "/products" },
      { label: "SKU 매칭", href: "/sku-matching" },
      { label: "상품 매핑", href: "/products/mapping" },
      { label: "SEO 최적화", href: "/seo" },
      { label: "가격 관리", href: "/pricing" },
      { label: "AI 이미지", href: "/image-studio" },
    ],
  },
  {
    icon: "📊",
    label: "통계",
    items: [
      { label: "성장 허브", href: "/growth" },
      { label: "원큐 운영", href: "/flow" },
    ],
  },
  { icon: "₩", label: "정산", href: "/settlement" },
  {
    icon: "⚡",
    label: "작업",
    items: [
      { label: "퀵수집", href: "/quick-collect" },
      { label: "통합 작업관리", href: "/operations" },
      { label: "승인 작업함", href: "/approvals" },
      { label: "워크플로우", href: "/automation" },
      { label: "AI 운영 Agent", href: "/ai" },
    ],
  },
  { icon: "≡", label: "로그", href: "/operations" },
  {
    icon: "⚙",
    label: "설정",
    items: [
      { label: "API 연결 설정", href: "/settings/integrations" },
      { label: "연동 현황", href: "/integrations" },
      { label: "환경설정", href: "/settings" },
      { label: "계정·권한", href: "/account" },
      { label: "출시 준비", href: "/release" },
      { label: "시작하기", href: "/onboarding" },
      { label: "사용자 매뉴얼", href: "/help" },
    ],
  },
];

function isPathActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function groupTarget(group: NavGroup) {
  return group.href ?? group.items?.[0]?.href ?? "/";
}

export function Sidebar() {
  const pathname = usePathname();
  const activeGroup =
    groups.find((group) => {
      if (group.href && isPathActive(pathname, group.href)) return true;
      return (group.items ?? []).some((item) => isPathActive(pathname, item.href));
    }) ?? groups[0];

  return (
    <aside className="sidebar playautoSidebar">
      <div className="brand compactBrand">
        <span className="brandMark">M</span>
        <div>
          <strong>{PRODUCT_NAME}</strong>
          <small>{PRODUCT_TAGLINE}</small>
        </div>
      </div>

      <div className="sidebarWorkbench">
        <nav className="primaryRail" aria-label="업무 분류">
          {groups.map((group) => {
            const active = group.label === activeGroup.label;
            return (
              <Link
                className={active ? "primaryRailItem primaryRailItemActive" : "primaryRailItem"}
                href={groupTarget(group)}
                key={group.label}
                title={group.label}
              >
                <span className="primaryRailIcon">{group.icon}</span>
                <span>{group.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="secondaryRail">
          <div className="secondaryRailHead">
            <span>{activeGroup.icon}</span>
            <strong>{activeGroup.label}</strong>
          </div>

          <nav className="secondaryRailNav" aria-label={`${activeGroup.label} 세부 메뉴`}>
            {activeGroup.items?.length ? (
              activeGroup.items.map((item) => {
                const active = isPathActive(pathname, item.href);
                return (
                  <Link
                    className={active ? "secondaryRailItem secondaryRailItemActive" : "secondaryRailItem"}
                    href={item.href}
                    key={item.href}
                  >
                    <span className="navRail" />
                    <span>{item.label}</span>
                  </Link>
                );
              })
            ) : (
              <Link className="secondaryRailItem secondaryRailItemActive" href={groupTarget(activeGroup)}>
                <span className="navRail" />
                <span>{activeGroup.label} 화면</span>
              </Link>
            )}
          </nav>

          <div className="secondaryRailFooter">
            <Link href="/settings">환경설정</Link>
            <Link href="/account">내 정보</Link>
          </div>
        </div>
      </div>

      <div className="sidebarFoot">
        <span className="statusDot" />
        커머스 API v4
      </div>
    </aside>
  );
}
