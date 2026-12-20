"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import type { ProductRow } from "@/lib/api";
import { MobileProductCards } from "@/components/mobile-workspace-cards";
import { koStatus } from "@/lib/ko-labels";
import { createBulkPriceProposals } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

type QueryState = {
  keyword: string;
  status: string;
  channel: string;
  offset: number;
  limit: number;
};

function csvCell(value: unknown) {
  const text = String(value ?? "");
  return `"${text.replaceAll('"', '""')}"`;
}

function buildQuery(query: QueryState, patch: Partial<QueryState> & { selected?: number | null }) {
  const params = new URLSearchParams();
  const merged = { ...query, ...patch };
  if (merged.keyword) params.set("keyword", merged.keyword);
  if (merged.status) params.set("status", merged.status);
  if (merged.channel) params.set("channel", merged.channel);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  if (patch.selected) params.set("selected", String(patch.selected));
  const value = params.toString();
  return value ? `/products?${value}` : "/products";
}

export function ProductWorkspace({
  items,
  query,
  notice,
  error,
}: {
  items: ProductRow[];
  query: QueryState;
  notice: string;
  error: string;
}) {
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const selectedRows = useMemo(
    () => items.filter((row) => selected.has(row.id)),
    [items, selected],
  );
  const allSelected = items.length > 0 && selected.size === items.length;

  function toggle(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleAll() {
    setSelected(allSelected ? new Set() : new Set(items.map((row) => row.id)));
  }

  function exportCsv() {
    if (!selectedRows.length) return;
    const header = [
      "SKU",
      "상품명",
      "브랜드",
      "카테고리",
      "공급처",
      "공급가",
      "공급처재고",
      "최저판매가",
      "최고판매가",
      "채널",
      "상태",
      "판매 등록 수",
    ];
    const lines = [
      header.map(csvCell).join(","),
      ...selectedRows.map((row) =>
        [
          row.sku,
          row.name,
          row.brand,
          row.category,
          row.supplier_name,
          row.best_supply_price_krw,
          row.supplier_stock_qty ?? "",
          row.min_sale_price_krw,
          row.max_sale_price_krw,
          row.channels.join("|"),
          row.status,
          row.listing_count,
        ]
          .map(csvCell)
          .join(","),
      ),
    ];
    const blob = new Blob(["\uFEFF" + lines.join("\n")], {
      type: "text/csv;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `autoseller-products-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const statuses = [
    ["", "전체"],
    ["draft", "초안"],
    ["review", "검토"],
    ["ready", "등록 준비"],
    ["active", "판매"],
    ["paused", "중지"],
    ["archived", "보관"],
  ];

  return (
    <>
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <div className="operatorWorkspaceGrid">
      <section className="workspaceToolbar panel" aria-label="상품 검색·상태 필터">
        <form className="workspaceSearch" action="/products" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="keyword"
              defaultValue={query.keyword}
              placeholder="SKU · 상품명 · 브랜드 검색"
            />
          </div>
          <select name="channel" defaultValue={query.channel}>
            <option value="">전체 채널</option>
            <option value="coupang">쿠팡</option>
            <option value="smartstore">스마트스토어</option>
          </select>
          <input type="hidden" name="status" value={query.status} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">검색</button>
          <Link className="ghostButton" href="/products">초기화</Link>
        </form>

        <div className="statusTabs" aria-label="상품 상태 필터">
          {statuses.map(([value, label]) => (
            <Link
              key={value || "all"}
              className={`statusTab ${query.status === value ? "statusTabActive" : ""}`}
              href={buildQuery(query, { status: value, offset: 0 })}
            >
              {label}
            </Link>
          ))}
        </div>
      </section>

      {selected.size ? (
        <form action={createBulkPriceProposals} className="selectionActionBar">
          {Array.from(selected).map((id) => (
            <input key={id} type="hidden" name="product_ids" value={id} />
          ))}
          <div className="selectionSummary">
            <strong>{selected.size}개 선택</strong>
            <span>외부 변경은 승인 전까지 실행되지 않습니다.</span>
          </div>
          <div className="selectionActions">
            <button className="primaryButton" type="submit">
              가격 변경안 생성
            </button>
            <button className="ghostButton" type="button" onClick={exportCsv}>
              CSV 내보내기
            </button>
            <button
              className="ghostButton"
              type="button"
              onClick={() => setSelected(new Set())}
            >
              선택 해제
            </button>
          </div>
        </form>
      ) : null}

      <section className="panel tablePanel productWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">통합 상품 운영</span>
            <h2>통합 상품 원장</h2>
          </div>
          <div className="gridHeadRight">
            <div className="gridActionToolbar">
              <Link href="/sourcing">상품 소싱</Link>
              <Link href="/products/mapping">상품 매핑</Link>
              <Link href="/seo">SEO 진단</Link>
              <Link href="/pricing">가격</Link>
              <Link href="/inventory">재고</Link>
            </div>
            <div className="tableHeadMeta">
              <span>현재 페이지 {items.length}건</span>
              <span>시작 위치 {query.offset}</span>
            </div>
          </div>
        </div>

        <MobileProductCards items={items} selected={selected} toggle={toggle}
          hrefFor={(id) => buildQuery(query, { selected: id })} />
        <div className="tableWrap mobileCardsTableFallback">
          <table>
            <thead>
              <tr>
                <th className="checkCell">
                  <input
                    className="rowCheckbox"
                    type="checkbox"
                    checked={allSelected}
                    onChange={toggleAll}
                    aria-label="현재 페이지 전체 선택"
                  />
                </th>
                <th>SKU / 상품</th>
                <th>공급처</th>
                <th>공급가</th>
                <th>재고</th>
                <th>판매가</th>
                <th>판매채널</th>
                <th>판매 등록</th>
                <th>상태</th>
                <th>수정</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const checked = selected.has(row.id);
                const saleText = row.min_sale_price_krw
                  ? row.min_sale_price_krw === row.max_sale_price_krw
                    ? `₩${won.format(row.min_sale_price_krw)}`
                    : `₩${won.format(row.min_sale_price_krw)} ~ ₩${won.format(row.max_sale_price_krw)}`
                  : "—";
                return (
                  <tr key={row.id} className={checked ? "bulkSelectedRow" : ""}>
                    <td className="checkCell">
                      <input
                        className="rowCheckbox"
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggle(row.id)}
                        aria-label={`${row.name} 선택`}
                      />
                    </td>
                    <td className="productIdentityCell">
                      <Link
                        className="rowLink"
                        href={buildQuery(query, { selected: row.id })}
                      >
                        <strong>{row.name}</strong>
                        <small className="cellSub mono">{row.sku}</small>
                        <small className="cellSub">{row.brand || "브랜드 미지정"} · {row.category || "카테고리 미지정"}</small>
                      </Link>
                    </td>
                    <td>
                      <strong>
                        {row.supplier_name || (row.supplier_count ? "공급정보 미확인" : "미연결")}
                      </strong>
                      <small className="cellSub">
                        {row.supplier_count ? `${row.supplier_count}개 오퍼 · 매핑센터에서 확인` : "공급처 오퍼 없음"}
                      </small>
                    </td>
                    <td>{row.best_supply_price_krw ? `₩${won.format(row.best_supply_price_krw)}` : "—"}</td>
                    <td>
                      <span className={row.supplier_stock_qty === 0 ? "dangerText" : ""}>
                        {row.supplier_stock_qty === null ? "미확인" : won.format(row.supplier_stock_qty)}
                      </span>
                    </td>
                    <td>{saleText}</td>
                    <td>
                      <div className="channelPills">
                        {row.channels.length
                          ? row.channels.map((channel) => (
                              <span className="channelPill" key={channel}>{channel}</span>
                            ))
                          : <span className="muted">미등록</span>}
                      </div>
                    </td>
                    <td>
                      <strong>활성 {row.active_listing_count}개</strong>
                      <small className="cellSub">중지 {row.paused_listing_count}개 · 전체 {row.listing_count}개</small>
                    </td>
                    <td><span className="statePill">{koStatus(row.status)}</span></td>
                    <td className="mono">{new Date(row.updated_at).toLocaleDateString("ko-KR")}</td>
                  </tr>
                );
              })}
              {!items.length ? (
                <tr>
                  <td className="emptyCell" colSpan={10}>
                    조건에 맞는 상품이 없습니다.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="tablePager">
          <Link
            className={`ghostButton ${query.offset <= 0 ? "disabledButton" : ""}`}
            aria-disabled={query.offset <= 0}
            href={buildQuery(query, { offset: Math.max(0, query.offset - query.limit) })}
          >
            ← 이전
          </Link>
          <span>
            {query.offset + 1}–{query.offset + items.length}
          </span>
          <Link
            className={`ghostButton ${items.length < query.limit ? "disabledButton" : ""}`}
            aria-disabled={items.length < query.limit}
            href={buildQuery(query, { offset: query.offset + query.limit })}
          >
            다음 →
          </Link>
        </div>
      </section>
      </div>
    </>
  );
}
