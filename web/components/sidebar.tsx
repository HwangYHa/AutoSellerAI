"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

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
      { label: "상품 매핑", href: "/products/mapping" },
      { label: "SEO 최적화", href: "/seo" },
      { label: "가격 관리", href: "/pricing" },
      { label: "AI 이미지 스튜디오", href: "/image-studio" },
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
      { label: "승인 작업함", href: "/approvals" },
      { label: "워크플로우", href: "/automation" },
      { label: "AI 운영 에이전트", href: "/ai" },
    ],
  },
  { icon: "≡", label: "로그", href: "/operations" },
  {
    icon: "⚙",
    label: "설정",
    items: [
      { label: "연동", href: "/integrations" },
      { label: "환경설정", href: "/settings" },
      { label: "계정·권한", href: "/account" },
      { label: "출시 준비", href: "/release" },
      { label: "시작하기", href: "/onboarding" },
    ],
  },
]

function isActive(pathname: string, href: string) {
  if (href === "/") return pathname === "/";
  return pathname === href || pathname.startsWith(`${href}/`);
}

function isChildActive(pathname: string, href: string) {
  return pathname === href;
}

export function Sidebar() {
  const pathname = usePathname();

  return (
    <aside className="sidebar">
      <div className="brand compactBrand">
        <span className="brandMark">A</span>
        <div>
          <strong>AutoSellerAI</strong>
          <small>Commerce OS v4</small>
        </div>
      </div>

      <nav className="navTree" aria-label="주요 메뉴">
        {groups.map((group) => {
          if (group.href) {
            const active = isActive(pathname, group.href);
            return (
              <Link
                className={`navTopItem ${active ? "navActive" : ""}`}
                href={group.href}
                key={group.label}
              >
                <span className="navIcon">{group.icon}</span>
                <span>{group.label}</span>
              </Link>
            );
          }

          const childActive = (group.items ?? []).some((item) =>
            isChildActive(pathname, item.href),
          );

          return (
            <section className="navGroup" key={group.label}>
              <div className={`navGroupLabel ${childActive ? "navGroupActive" : ""}`}>
                <span className="navIcon">{group.icon}</span>
                <span>{group.label}</span>
              </div>
              <div className="navChildren">
                {(group.items ?? []).map((item) => {
                  const active = isChildActive(pathname, item.href);
                  return (
                    <Link
                      className={`navChild ${active ? "navActive" : ""}`}
                      href={item.href}
                      key={`${group.label}:${item.href}:${item.label}`}
                    >
                      <span className="navRail" />
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
              </div>
            </section>
          );
        })}
      </nav>

      <div className="sidebarFoot">
        <span className="statusDot" />
        커머스 API v4
      </div>
    </aside>
  );
}
