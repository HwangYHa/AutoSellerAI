"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import type { InventoryBoard } from "@/lib/api";
import {
  createInventoryStockProposals,
  saveInventoryPolicies,
} from "./actions";

const number = new Intl.NumberFormat("ko-KR");

type QueryState = {
  keyword: string;
  risk: string;
  offset: number;
  limit: number;
};

function buildQuery(query: QueryState, patch: Partial<QueryState>) {
  const merged = { ...query, ...patch };
  const params = new URLSearchParams();
  if (merged.keyword) params.set("keyword", merged.keyword);
  if (merged.risk) params.set("risk", merged.risk);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  const value = params.toString();
  return value ? "/inventory?" + value : "/inventory";
}

function riskLabel(value: string) {
  if (value === "SOLD_OUT") return "품절";
  if (value === "LOW") return "저재고";
  if (value === "STALE") return "오래된 재고";
  if (value === "UNKNOWN") return "재고 미확인";
  if (value === "OK") return "정상";
  return value;
}

function stockStatusLabel(value: string) {
  if (value === "VERIFIED") return "검증 완료";
  if (value === "UNVERIFIED") return "검증 필요";
  return "오퍼 없음";
}

function actionLabel(value: string) {
  if (value === "sold_out") return "품절 제안";
  if (value === "restore") return "복구 제안";
  return "대상 아님";
}

export function InventoryWorkspace({
  data,
  query,
  notice,
  error,
}: {
  data: InventoryBoard;
  query: QueryState;
  notice: string;
  error: string;
}) {
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [panel, setPanel] = useState<"policy" | "proposal" | "">("");

  const selectedRows = useMemo(
    () => data.items.filter((row) => selected.has(row.product_id)),
    [data.items, selected],
  );
  const eligibleRows = useMemo(
    () => selectedRows.filter((row) => row.proposal_eligible),
    [selectedRows],
  );
  const allSelected =
    data.items.length > 0 && selected.size === data.items.length;

  function toggle(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    setPanel("");
  }

  function toggleAll() {
    setSelected(
      allSelected
        ? new Set()
        : new Set(data.items.map((row) => row.product_id)),
    );
    setPanel("");
  }

  const riskTabs = [
    ["", "전체"],
    ["SOLD_OUT", "품절"],
    ["LOW", "저재고"],
    ["STALE", "오래된 재고"],
    ["UNKNOWN", "미확인"],
    ["OK", "정상"],
  ];

  return (
    <>
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <div className="operatorWorkspaceGrid">
      <section className="workspaceToolbar panel" aria-label="재고 검색·상태 필터">
        <form className="workspaceSearch" action="/inventory" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="keyword"
              defaultValue={query.keyword}
              placeholder="SKU · 상품명 · 브랜드 검색"
            />
          </div>
          <input type="hidden" name="risk" value={query.risk} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">
            검색
          </button>
          <Link className="ghostButton" href="/inventory">
            초기화
          </Link>
        </form>

        <div className="statusTabs" aria-label="재고 위험 필터">
          {riskTabs.map(([value, label]) => (
            <Link
              key={value || "all"}
              className={
                "statusTab " +
                (query.risk === value ? "statusTabActive" : "")
              }
              href={buildQuery(query, { risk: value, offset: 0 })}
            >
              {label}
            </Link>
          ))}
        </div>
      </section>

      {selected.size ? (
        <section className="inventorySelectionStack">
          <div className="selectionActionBar">
            <div className="selectionSummary">
              <strong>{selected.size}개 상품 선택</strong>
              <span>
                재고 Proposal 가능 {eligibleRows.length}개 · 미검증/STALE 재고는 자동 제외
              </span>
            </div>
            <div className="selectionActions">
              <button
                className="ghostButton"
                type="button"
                onClick={() =>
                  setPanel((value) => (value === "policy" ? "" : "policy"))
                }
              >
                정책 편집
              </button>
              <button
                className="primaryButton"
                type="button"
                onClick={() =>
                  setPanel((value) => (value === "proposal" ? "" : "proposal"))
                }
              >
                재고변경 Preview
              </button>
              <button
                className="ghostButton"
                type="button"
                onClick={() => {
                  setSelected(new Set());
                  setPanel("");
                }}
              >
                선택 해제
              </button>
            </div>
          </div>

          {panel === "policy" ? (
            <form action={saveInventoryPolicies} className="panel inventoryPolicyEditor">
              <input type="hidden" name="return_to" value={buildQuery(query, {})} />
              {selectedRows.map((row) => (
                <input
                  key={row.product_id}
                  type="hidden"
                  name="product_ids"
                  value={row.product_id}
                />
              ))}
              <div className="panelHead">
                <div>
                  <span className="eyebrow">BULK INVENTORY POLICY</span>
                  <h2>선택 상품 재고 정책</h2>
                </div>
                <span className="statePill">외부 변경 0건</span>
              </div>
              <div className="inventoryPolicyFields">
                <label>
                  <span>안전재고</span>
                  <input
                    type="number"
                    min="0"
                    name="safety_stock"
                    placeholder="변경하지 않음"
                  />
                </label>
                <label>
                  <span>예약재고</span>
                  <input
                    type="number"
                    min="0"
                    name="reserved_qty"
                    placeholder="변경하지 않음"
                  />
                </label>
                <label>
                  <span>자동 품절</span>
                  <select name="auto_soldout" defaultValue="unchanged">
                    <option value="unchanged">변경하지 않음</option>
                    <option value="true">ON</option>
                    <option value="false">OFF</option>
                  </select>
                </label>
                <label>
                  <span>판매 가능</span>
                  <select name="sellable" defaultValue="unchanged">
                    <option value="unchanged">변경하지 않음</option>
                    <option value="true">허용</option>
                    <option value="false">차단</option>
                  </select>
                </label>
              </div>
              <label className="inventoryPolicyNote">
                <span>운영 메모</span>
                <input
                  name="note"
                  maxLength={500}
                  placeholder="선택 상품에 공통으로 남길 메모"
                />
              </label>
              <div className="inventoryPolicyFooter">
                <p>
                  빈 값은 기존 설정을 유지합니다. 정책 저장만으로 쿠팡/스마트스토어 재고는 변경되지 않습니다.
                </p>
                <button className="primaryButton" type="submit">
                  정책 저장
                </button>
              </div>
            </form>
          ) : null}

          {panel === "proposal" ? (
            <form action={createInventoryStockProposals} className="panel inventoryProposalPreview">
              <input type="hidden" name="return_to" value={buildQuery(query, {})} />
              {eligibleRows.map((row) => (
                <input
                  key={row.product_id}
                  type="hidden"
                  name="product_ids"
                  value={row.product_id}
                />
              ))}
              <div className="panelHead">
                <div>
                  <span className="eyebrow">재고 변경 미리보기</span>
                  <h2>승인 요청 전 재고변경 미리보기</h2>
                </div>
                <span className="riskPill">승인 전 외부변경 0건</span>
              </div>

              <div className="tableWrap inventoryPreviewTable">
                <table>
                  <thead>
                    <tr>
                      <th>상품</th>
                      <th>검증 재고</th>
                      <th>안전+예약</th>
                      <th>판매가능 재고</th>
                      <th>제안</th>
                      <th>채널 판매 등록</th>
                      <th>근거</th>
                    </tr>
                  </thead>
                  <tbody>
                    {eligibleRows.map((row) => (
                      <tr key={row.product_id}>
                        <td>
                          <strong>{row.product_name}</strong>
                          <small className="cellSub mono">{row.sku}</small>
                        </td>
                        <td>{number.format(row.observed_stock ?? 0)}</td>
                        <td>
                          {row.safety_stock} + {row.reserved_qty} ={" "}
                          {row.threshold_stock}
                        </td>
                        <td>
                          {row.sellable_stock === null
                            ? "—"
                            : number.format(row.sellable_stock)}
                        </td>
                        <td>
                          <span className="riskPill">
                            {actionLabel(row.proposal_action)}
                          </span>
                        </td>
                        <td>
                          활성 {row.active_listing_count}개
                          <small className="cellSub">
                            중지 {row.paused_listing_count}개
                          </small>
                        </td>
                        <td>
                          <small className="cellSub">
                            검증 오퍼 {row.verified_stock_offer_count} / 실제 오퍼{" "}
                            {row.real_offer_count}
                          </small>
                          <small className="cellSub">
                            {row.offer_last_synced_at
                              ? new Date(row.offer_last_synced_at).toLocaleString("ko-KR")
                              : "검증시각 없음"}
                          </small>
                        </td>
                      </tr>
                    ))}
                    {!eligibleRows.length ? (
                      <tr>
                        <td className="emptyCell" colSpan={7}>
                          선택 항목 중 안전하게 재고 변경안을 만들 수 있는 상품이 없습니다.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>

              <div className="inventoryPolicyFooter">
                <p>
                  다옵션 상품의 복구는 옵션별 재고 근거가 없으면 서버에서 자동 차단됩니다.
                </p>
                <button
                  className="primaryButton"
                  type="submit"
                  disabled={!eligibleRows.length}
                >
                  승인 요청 생성
                </button>
              </div>
            </form>
          ) : null}
        </section>
      ) : null}

      <section className="panel tablePanel inventoryWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">검증 재고 관리</span>
            <h2>통합 재고 원장</h2>
          </div>
          <div className="gridHeadRight">
            <div className="gridActionToolbar">
              <Link href="/products/mapping">매핑/검증</Link>
              <Link href="/pricing">가격</Link>
              <Link href="/approvals">재고 승인</Link>
              <Link href="/automation">재고 자동화</Link>
            </div>
            <div className="tableHeadMeta">
              <span>검색 결과 {number.format(data.count)}건</span>
              <span>현재 페이지 {data.items.length}건</span>
            </div>
          </div>
        </div>

        <div className="tableWrap">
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
                <th>재고 검증</th>
                <th>관측재고</th>
                <th>판매가능</th>
                <th>안전 / 예약</th>
                <th>채널 판매 등록</th>
                <th>자동화</th>
                <th>위험</th>
                <th>최근 검증</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => {
                const checked = selected.has(row.product_id);
                return (
                  <tr
                    key={row.product_id}
                    className={checked ? "bulkSelectedRow" : ""}
                  >
                    <td className="checkCell">
                      <input
                        className="rowCheckbox"
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggle(row.product_id)}
                        aria-label={row.product_name + " 선택"}
                      />
                    </td>
                    <td className="productIdentityCell">
                      <strong>{row.product_name}</strong>
                      <small className="cellSub mono">{row.sku}</small>
                      <small className="cellSub">
                        {row.brand || "브랜드 미지정"}
                      </small>
                    </td>
                    <td>
                      <span
                        className={
                          row.stock_verified ? "statePill" : "riskPill"
                        }
                      >
                        {stockStatusLabel(row.stock_status)}
                      </span>
                      <small className="cellSub">
                        검증 오퍼 {row.verified_stock_offer_count} / 실제 오퍼{" "}
                        {row.real_offer_count}
                      </small>
                      {!row.stock_verified ? (
                        <Link
                          className="inlineLink"
                          href={"/products/mapping/" + row.product_id}
                        >
                          매핑/검증 →
                        </Link>
                      ) : null}
                    </td>
                    <td>
                      {row.observed_stock === null
                        ? "—"
                        : number.format(row.observed_stock)}
                    </td>
                    <td>
                      {row.sellable_stock === null
                        ? "—"
                        : number.format(row.sellable_stock)}
                    </td>
                    <td>
                      {row.safety_stock} / {row.reserved_qty}
                      <small className="cellSub">
                        기준 {row.threshold_stock}
                      </small>
                    </td>
                    <td>
                      {row.active_listing_count} active
                      <small className="cellSub">
                        {row.paused_listing_count} paused
                      </small>
                    </td>
                    <td>
                      {row.auto_soldout_enabled ? "켜짐" : "꺼짐"}
                      <small className="cellSub">
                        {row.auto_sold_out
                          ? "자동 품절 적용중"
                          : row.last_action || "대기"}
                      </small>
                      {row.proposal_eligible ? (
                        <small className="cellSub">
                          {actionLabel(row.proposal_action)} 가능
                        </small>
                      ) : null}
                    </td>
                    <td>
                      <span className={row.risk === "OK" ? "statePill" : "riskPill"}>
                        {riskLabel(row.risk)}
                      </span>
                      {row.last_error ? (
                        <small className="cellSub dangerText">
                          {row.last_error}
                        </small>
                      ) : null}
                    </td>
                    <td className="mono">
                      {row.offer_last_synced_at
                        ? new Date(row.offer_last_synced_at).toLocaleString("ko-KR")
                        : "—"}
                    </td>
                  </tr>
                );
              })}
              {!data.items.length ? (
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
            className={
              "ghostButton " + (query.offset <= 0 ? "disabledButton" : "")
            }
            aria-disabled={query.offset <= 0}
            href={buildQuery(query, {
              offset: Math.max(0, query.offset - query.limit),
            })}
          >
            ← 이전
          </Link>
          <span>
            {data.count ? query.offset + 1 : 0}–
            {query.offset + data.items.length} / {number.format(data.count)}
          </span>
          <Link
            className={
              "ghostButton " +
              (query.offset + data.items.length >= data.count
                ? "disabledButton"
                : "")
            }
            aria-disabled={query.offset + data.items.length >= data.count}
            href={buildQuery(query, {
              offset: query.offset + query.limit,
            })}
          >
            다음 →
          </Link>
        </div>
      </section>
      </div>
    </>
  );
}
