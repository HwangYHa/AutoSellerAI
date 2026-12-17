"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

const tabs = [
  ["⌂", "홈", "/"],
  ["주문", "주문", "/orders"],
  ["상품", "상품", "/products"],
  ["재고", "재고", "/inventory"],
  ["자동화", "자동화", "/automation"],
  ["정산", "정산", "/settlement"],
  ["연동", "연동", "/integrations"],
];

const targets = [
  ["products", "상품명 / SKU"],
  ["orders", "주문번호 / 상품명"],
  ["settlement", "정산 주문번호 / SKU"],
];

export function TopWorkbenchBar() {
  const pathname = usePathname();
  const router = useRouter();
  const [target, setTarget] = useState("products");
  const [keyword, setKeyword] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const q = keyword.trim();
    if (!q) return;
    const path = target === "orders" ? "/orders" : target === "settlement" ? "/settlement" : "/products";
    router.push(`${path}?keyword=${encodeURIComponent(q)}`);
  }

  return (
    <header className="topWorkbenchBar">
      <div className="topBrandRow">
        <Link className="sellerCenterBadge" href="/">판매자센터</Link>
        <div className="topUtilities">
          <Link href="/automation" title="스케줄러">▦</Link>
          <Link href="/threads" title="메시지/Threads">◉</Link>
          <Link href="/operations" title="작업 알림">●</Link>
          <Link href="/account" title="계정">♟</Link>
        </div>
        <span className="topAnnouncement">AutoSellerAI Commerce OS · 개인 전용 무제한 운영</span>
      </div>

      <div className="workbenchTabRow">
        <nav className="workspaceTabs" aria-label="업무 작업공간">
          {tabs.map(([icon, label, href]) => {
            const active = href === "/" ? pathname === "/" : pathname.startsWith(href);
            return (
              <Link className={active ? "workspaceTab workspaceTabActive" : "workspaceTab"} href={href} key={href}>
                <span>{icon}</span>
                <strong>{label}</strong>
              </Link>
            );
          })}
        </nav>

        <form className="globalWorkbenchSearch" onSubmit={submit}>
          <select value={target} onChange={(e) => setTarget(e.target.value)} aria-label="전역 검색 대상">
            {targets.map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </select>
          <input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="검색어 입력" aria-label="전역 검색어" />
          <button type="submit" aria-label="검색">⌕</button>
        </form>

        <div className="quickActionBar">
          <Link className="quickButton quickRegister" href="/sourcing">◆ 퀵등록</Link>
          <Link className="quickButton quickCollect" href="/flow">⚡ 퀵수집</Link>
          <Link className="quickSettings" href="/settings" title="환경설정">⚙</Link>
        </div>
      </div>
    </header>
  );
}
