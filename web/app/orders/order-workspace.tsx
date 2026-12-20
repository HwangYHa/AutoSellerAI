"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useFormStatus } from "react-dom";

import type { OrderRow, OrderSyncStatus } from "@/lib/api";
import { MobileOrderCards } from "@/components/mobile-workspace-cards";
import { koStatus } from "@/lib/ko-labels";
import { bulkHoldOrders, bulkReleaseOrders, collectMarketplaceOrders, reconcileOrderMappings } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

type QueryState = {
  keyword: string;
  status: string;
  platform: string;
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
  if (merged.platform) params.set("platform", merged.platform);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  if (patch.selected) params.set("selected", String(patch.selected));
  const value = params.toString();
  return value ? `/orders?${value}` : "/orders";
}

function SyncButton({ disabled }: { disabled: boolean }) {
  const { pending } = useFormStatus();
  return <button className="primaryButton" type="submit" disabled={disabled || pending}>
    {pending ? "요청 중…" : "주문 동기화"}
  </button>;
}

export function OrderWorkspace({
  items,
  query,
  sync,
  notice,
  error,
}: {
  items: OrderRow[];
  query: QueryState;
  sync: OrderSyncStatus;
  notice: string;
  error: string;
}) {
  const router = useRouter();
  const isSyncing = sync.latest?.status === "queued" || sync.latest?.status === "running";
  useEffect(() => {
    if (!sync.channels.length || (!sync.automatic && !isSyncing)) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") router.refresh();
    }, isSyncing ? 5_000 : 20_000);
    return () => window.clearInterval(timer);
  }, [router, sync.automatic, sync.channels.length, isSyncing]);

  const [selected, setSelected] = useState<Set<number>>(new Set());
  const selectedRows = useMemo(
    () => items.filter((row) => selected.has(row.id)),
    [items, selected],
  );
  const selectedItemIds = useMemo(
    () => Array.from(new Set(selectedRows.flatMap((row) => row.order_item_ids))),
    [selectedRows],
  );
  const allSelected = items.length > 0 && selected.size === items.length;
  const returnTo = buildQuery(query, {});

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
      "채널",
      "주문번호",
      "상품",
      "수취인",
      "상품수",
      "판매금액",
      "공급처",
      "발주상태",
      "송장대기",
      "배송보류",
      "클레임 보호",
      "예외",
      "주문상태",
      "주문일시",
    ];
    const lines = [
      header.map(csvCell).join(","),
      ...selectedRows.map((row) =>
        [
          row.platform,
          row.external_order_id,
          row.product_names.join(" | "),
          row.receiver_name,
          row.item_count,
          row.amount_krw,
          row.supplier_codes.join("|"),
          row.fulfillment_states.join("|"),
          row.tracking_wait_count,
          row.shipment_hold_count,
          row.claim_blocked_count,
          row.exception_count,
          row.status,
          row.ordered_at,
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
    anchor.download = `autoseller-orders-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const statuses = [
    ["", "전체"],
    ["new", "신규"],
    ["exception", "오류"],
    ["ready_to_fulfill", "발주 대기"],
    ["fulfilling", "처리중"],
    ["shipped", "배송중"],
    ["completed", "완료"],
    ["cancelled", "취소"],
  ];

  return (
    <>
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <div className="operatorWorkspaceGrid">
      <section className="workspaceToolbar panel" aria-label="주문 검색·상태 필터">
        <form className="workspaceSearch" action="/orders" method="get">
          <div className="searchField">
            <span aria-hidden="true">⌕</span>
            <input
              key={query.keyword}
              name="keyword"
              type="search"
              aria-label="수집된 주문 검색"
              defaultValue={query.keyword}
              placeholder="주문번호 · 상품주문번호 · 상품명 검색"
            />
          </div>
          <select name="platform" defaultValue={query.platform}>
            <option value="">전체 채널</option>
            <option value="coupang">쿠팡</option>
            <option value="smartstore">스마트스토어</option>
          </select>
          <input type="hidden" name="status" value={query.status} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">검색</button>
          <Link className="ghostButton" href="/orders">초기화</Link>
        </form>

        <div className="statusTabs" aria-label="주문 상태 필터">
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
        <div className="orderSyncToolbar">
          <form action={collectMarketplaceOrders} className="orderSyncControls">
            <input type="hidden" name="return_to" value={returnTo} />
            <label htmlFor="order-sync-period">동기화 기간</label>
            <select id="order-sync-period" name="hours" defaultValue="168">
              <option value="24">최근 1일</option>
              <option value="168">최근 7일</option>
              <option value="720">최근 30일</option>
            </select>
            <SyncButton disabled={!sync.channels.length} />
          </form>
          <form action={reconcileOrderMappings}>
            <input type="hidden" name="return_to" value={returnTo} />
            <button className="ghostButton" type="submit">안전 매핑 재조정</button>
          </form>
        </div>
        <div className="orderSyncStatus muted" aria-live="polite">
          {sync.channels.length ? (
            <>
              <span>{sync.channels.map((channel) => channel === "coupang" ? "쿠팡" : "스마트스토어").join(" · ")}</span>
              <span>{sync.automatic ? `자동 동기화 ${sync.interval_minutes}분 간격` : "자동 동기화 꺼짐"}</span>
              {sync.last_success_at ? (
                <span>최근 성공 {new Date(sync.last_success_at).toLocaleString("ko-KR", { timeZone: "Asia/Seoul" })}</span>
              ) : null}
              {sync.latest ? <span>#{sync.latest.id} {koStatus(sync.latest.status)}{sync.latest.new > 0 ? ` · 원장 추가 ${sync.latest.new}건` : ""}</span> : null}
              {Object.entries(sync.latest?.collected ?? {}).map(([channel, count]) => (
                <span key={channel}>{channel === "coupang" ? "쿠팡" : "스마트스토어"} 조회 품목 {count}건</span>
              ))}
            </>
          ) : <Link href="/integrations">판매채널 API 연동 설정</Link>}
        </div>
        {sync.latest?.error ? <div className="errorBanner" role="alert">{sync.latest.error}</div> : null}
      </section>

      {selected.size ? (
        <form action={bulkHoldOrders} className="selectionActionBar orderSelectionBar">
          <input type="hidden" name="return_to" value={returnTo} />
          {selectedItemIds.map((id) => (
            <input key={id} type="hidden" name="order_item_ids" value={id} />
          ))}
          <div className="selectionSummary">
            <strong>{selected.size}개 주문 · {selectedItemIds.length}개 품목 선택</strong>
            <span>배송 보류는 내부 운영 상태만 변경하며 클레임 보호는 해제하지 않습니다.</span>
          </div>
          <input
            className="bulkReason orderBulkReason"
            name="reason"
            placeholder="보류 사유 (예: 주소 확인, 고객 요청)"
            maxLength={500}
          />
          <div className="selectionActions">
            <button className="dangerButton" type="submit">
              배송 보류
            </button>
            <button className="ghostButton" type="submit" formAction={bulkReleaseOrders}>
              보류 해제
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

      <section className="panel tablePanel orderWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">주문 관리 · 주문 운영</span>
            <h2>주문 운영 원장</h2>
          </div>
          <div className="gridHeadRight">
            <div className="gridActionToolbar">
              <Link href="/fulfillment">발주·배송</Link>
              <Link href="/settlement">정산</Link>
              <Link href="/approvals">승인 작업함</Link>
            </div>
            <div className="tableHeadMeta">
              <span>현재 페이지 {items.length}건</span>
              <span>시작 위치 {query.offset}</span>
            </div>
          </div>
        </div>

        <MobileOrderCards items={items} selected={selected} toggle={toggle}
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
                <th>채널 / 주문</th>
                <th>상품</th>
                <th>수취인</th>
                <th>금액</th>
                <th>공급처 / 발주</th>
                <th>송장</th>
                <th>보류 / 클레임</th>
                <th>매핑 / 예외</th>
                <th>상태</th>
                <th>주문일시</th>
              </tr>
            </thead>
            <tbody>
              {items.map((row) => {
                const checked = selected.has(row.id);
                return (
                  <tr key={row.id} className={checked ? "bulkSelectedRow" : ""}>
                    <td className="checkCell">
                      <input
                        className="rowCheckbox"
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggle(row.id)}
                        aria-label={`주문 ${row.external_order_id} 선택`}
                      />
                    </td>
                    <td>
                      <Link
                        className="rowLink"
                        href={buildQuery(query, { selected: row.id })}
                      >
                        <strong>{row.platform}</strong>
                        <small className="cellSub mono">{row.external_order_id}</small>
                      </Link>
                    </td>
                    <td className="orderProductsCell">
                      <strong>{row.product_names[0] || "상품명 미확인"}</strong>
                      {row.product_names.slice(1).map((name) => (
                        <small className="cellSub" key={name}>{name}</small>
                      ))}
                      {row.item_count > row.product_names.length ? (
                        <small className="cellSub">외 {row.item_count - row.product_names.length}개 품목</small>
                      ) : null}
                    </td>
                    <td>{row.receiver_name || "—"}</td>
                    <td>₩{won.format(row.amount_krw)}</td>
                    <td>
                      <div className="channelPills">
                        {row.supplier_codes.length
                          ? row.supplier_codes.map((supplier) => (
                              <span className="channelPill" key={supplier}>{supplier}</span>
                            ))
                          : <span className="muted">공급처 미지정</span>}
                      </div>
                      <small className="cellSub">
                        {row.fulfillment_states.length
                          ? row.fulfillment_states.join(" · ")
                          : "발주 미생성"}
                      </small>
                    </td>
                    <td>
                      <span className={row.tracking_wait_count ? "riskPill" : "statePill"}>
                        {row.tracking_wait_count ? `${row.tracking_wait_count}건 대기` : "정상"}
                      </span>
                    </td>
                    <td>
                      <span className={row.shipment_hold_count ? "riskPill" : "statePill"}>
                        보류 {row.shipment_hold_count}
                      </span>
                      <small className={row.claim_blocked_count ? "cellSub dangerText" : "cellSub"}>
                        클레임 {row.claim_blocked_count}
                      </small>
                    </td>
                    <td className={row.mapping_exception_count ? "dangerText" : ""}>
                      <strong>{row.mapping_score_avg}/100</strong>
                      <small className="cellSub">
                        미확정 {row.mapping_exception_count} · 최저 {row.mapping_score_min}
                      </small>
                    </td>
                    <td><span className={row.status === "exception" ? "riskPill" : "statePill"}>{koStatus(row.status)}</span></td>
                    <td className="mono">{new Date(row.ordered_at).toLocaleString("ko-KR")}</td>
                  </tr>
                );
              })}
              {!items.length ? (
                <tr>
                  <td className="emptyCell" colSpan={11}>
                    조건에 맞는 주문이 없습니다.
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
