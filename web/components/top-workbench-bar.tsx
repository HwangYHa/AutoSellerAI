"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { PRODUCT_NAME, PRODUCT_TAGLINE } from "@/lib/brand";

const tabs = [
  ["⌂", "홈", "/"],
  ["주문", "주문", "/orders"],
  ["모바일", "모바일", "/mobile"],
  ["상품", "상품", "/products"],
  ["재고", "재고", "/inventory"],
  ["자동화", "자동화", "/automation"],
  ["정산", "정산", "/settlement"],
  ["연동", "연동", "/settings/integrations"],
  ["작업", "작업", "/operations"],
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
          <Link href="/help" title="사용자 매뉴얼" aria-label="사용자 매뉴얼">?</Link>
        </div>
        <span className="topAnnouncement">{PRODUCT_NAME} · {PRODUCT_TAGLINE} · 개인 전용</span>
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
          <details className="quickPopover">
            <summary className="quickButton quickRegister">◆ 퀵등록</summary>
            <div className="quickPopoverPanel">
              <strong>빠른 상품 등록</strong>
              <p>상품을 소싱하고 통합 상품으로 가져온 뒤 판매채널 등록 흐름으로 이어갑니다.</p>
              <Link href="/sourcing">① 상품 소싱</Link>
              <Link href="/products">② 통합 상품</Link>
              <Link href="/products/mapping">③ 공급처 매핑</Link>
              <Link href="/image-studio">④ 이미지 준비</Link>
            </div>
          </details>
          <details className="quickPopover quickPopoverRight">
            <summary className="quickButton quickCollect">⚡ 퀵수집</summary>
            <div className="quickPopoverPanel">
              <strong>안전한 데이터 수집</strong>
              <p>외부 mutation 없이 주문·상품·정산 데이터를 안전 작업 큐로 수집합니다.</p>
              <Link href="/quick-collect">① 퀵수집</Link>
              <Link href="/flow">② 원큐 운영</Link>
              <Link href="/orders">③ 주문 현황</Link>
              <Link href="/automation">④ 스케줄러 설정</Link>
              <Link href="/operations">⑤ 통합 작업관리</Link>
              <Link href="/sku-matching">⑥ SKU 매칭</Link>
              <Link href="/products/mapping">⑦ 공급처 자동 매칭</Link>
            </div>
          </details>
          <Link className="quickSettings" href="/settings" title="환경설정">⚙</Link>
        </div>
      </div>
    </header>
  );
}
