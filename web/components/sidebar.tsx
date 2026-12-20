"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { PRODUCT_NAME } from "@/lib/brand";
import { OperatorIcon, type OperatorIconName } from "@/components/operator-icons";

type NavItem = { label: string; href: string };
type NavGroup = { icon: OperatorIconName; label: string; href?: string; items?: NavItem[] };
const groups: NavGroup[] = [
  { icon: "home", label: "홈", href: "/" },
  { icon: "orders", label: "주문", items: [
    {label: "주문 현황",href: "/orders"},{label: "발주·배송",href: "/fulfillment"},
  ]},
  { icon: "question", label: "문의", items: [{label: "문의·소셜 운영",href: "/threads"}] },
  { icon: "inventory", label: "재고", href: "/inventory" },
  { icon: "products", label: "상품", items: [
    {label: "통합 상품",href: "/products"},{label: "상품 소싱",href: "/sourcing"},
    {label: "SKU 상품 매칭",href: "/sku-matching"},{label: "공급처 매핑",href: "/products/mapping"},
    {label: "가격 관리",href: "/pricing"},{label: "SEO 최적화",href: "/seo"},
    {label: "이미지 제작",href: "/image-studio"},
  ]},
  { icon: "chart", label: "통계", items: [{label: "성장 허브",href: "/growth"},{label: "원큐 운영",href: "/flow"}] },
  { icon: "settlement", label: "정산", href: "/settlement" },
  { icon: "tasks", label: "작업", items: [
    {label: "퀵수집",href: "/quick-collect"},{label: "통합 작업관리",href: "/operations"},
    {label: "승인 작업함",href: "/approvals"},{label: "자동화 스케줄",href: "/automation"},
    {label: "AI 운영 Agent",href: "/ai"},
  ]},
  { icon: "logs", label: "로그", href: "/operations" },
  { icon: "settings", label: "설정", items: [
    {label: "환경설정",href: "/settings"},{label: "API 연결 설정",href: "/settings/integrations"},
    {label: "연동 현황",href: "/integrations"},{label: "계정·권한",href: "/account"},
    {label: "사용자 매뉴얼",href: "/help"},{label: "출시 준비",href: "/release"},
  ]},
  { icon: "mobile", label: "모바일", href: "/mobile" },
];
function matches(path: string, href: string) {
  return href === "/" ? path === "/" : path === href || path.startsWith(href + "/");
}
export function Sidebar() {
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(false);
  const [chosen, setChosen] = useState<string | null>(null);
  const active = groups.find(g=> (g.href && matches(pathname,g.href)) ||
    g.items?.some(i=>matches(pathname,i.href))) ?? groups[0];
  const current = groups.find(g=>g.label===chosen) ?? active;
  return <aside className={expanded?"sidebar playautoSidebar operatorSidebar operatorSidebarOpen":
      "sidebar playautoSidebar operatorSidebar"}>
    <Link className="operatorSidebarLogo" href="/" aria-label={PRODUCT_NAME+" 홈"}><span className="operatorGlyph">M</span></Link>
    <button type="button" className="operatorMenuToggle" aria-label={expanded?"메뉴 접기":"전체 업무 메뉴 열기"}
      aria-expanded={expanded} onClick={()=>setExpanded(x=>!x)}>
      <OperatorIcon name={expanded?"close":"menu"} size={19}/></button>
    <nav className="primaryRail operatorPrimaryRail" aria-label="업무 분류">
      {groups.map(g => {
        const activeGroup = current.label===g.label;
        const href=g.href ?? g.items?.[0]?.href ?? "/";
        return <div className="operatorRailSlot" key={g.label}>
          <Link className={activeGroup?"primaryRailItem primaryRailItemActive":"primaryRailItem"}
            href={href} title={g.label} aria-label={g.label}
            onClick={()=>{setChosen(g.label);if(g.items?.length)setExpanded(true);else setExpanded(false);}}>
            <OperatorIcon name={g.icon} size={18}/>
            <span>{g.label}</span>
          </Link>
        </div>;
      })}
    </nav>
    {expanded ? <div className="secondaryRail operatorSecondaryRail">
      <div className="secondaryRailHead"><OperatorIcon name={current.icon} size={18}/><strong>{current.label}</strong>
        <button type="button" onClick={()=>setExpanded(false)} aria-label="하위 메뉴 닫기"><OperatorIcon name="close" size={16}/></button>
      </div>
      <nav className="secondaryRailNav" aria-label={current.label+" 메뉴"}>
        {(current.items ?? [{label:current.label+" 현황",href:current.href??"/"}]).map(item=>
          <Link href={item.href} key={item.href} onClick={()=>setExpanded(false)}
            className={matches(pathname,item.href)?"secondaryRailItem secondaryRailItemActive":"secondaryRailItem"}>
            <OperatorIcon name="arrow" size={12}/>{item.label}
          </Link>)}
      </nav>
      <div className="secondaryRailFooter">
        <Link href="/help">사용자 매뉴얼</Link><Link href="/settings/integrations">API 연결 설정</Link>
      </div>
    </div>:null}
    <Link className="operatorRailHelp" href="/help" title="사용자 매뉴얼" aria-label="사용자 매뉴얼">
      <OperatorIcon name="help" size={19}/>
    </Link>
  </aside>;
}
