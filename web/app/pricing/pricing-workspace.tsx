"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import type { PricingBoard } from "@/lib/api";
import { createPricingPriceProposals } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

function pct(value: number) {
  return `${(value * 100).toFixed(1)}%`;
}

type QueryState = {
  keyword: string;
  platform: string;
  risk: string;
  offset: number;
  limit: number;
};

function buildQuery(query: QueryState, patch: Partial<QueryState>) {
  const merged = { ...query, ...patch };
  const params = new URLSearchParams();
  if (merged.keyword) params.set("keyword", merged.keyword);
  if (merged.platform) params.set("platform", merged.platform);
  if (merged.risk) params.set("risk", merged.risk);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  const value = params.toString();
  return value ? `/pricing?${value}` : "/pricing";
}

function riskLabel(value: string) {
  if (value === "OK") return "정상";
  if (value === "BELOW_TARGET") return "목표 미달";
  if (value === "NEGATIVE") return "역마진";
  if (value === "COST_UNKNOWN") return "원가 미확인";
  return value;
}

function costLabel(value: string) {
  if (value === "VERIFIED") return "검증 완료";
  if (value === "UNVERIFIED") return "검증 필요";
  return "오퍼 없음";
}

export function PricingWorkspace({
  data,
  query,
  notice,
  error,
}: {
  data: PricingBoard;
  query: QueryState;
  notice: string;
  error: string;
}) {
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [previewOpen, setPreviewOpen] = useState(false);

  const selectedRows = useMemo(
    () => data.items.filter((row) => selected.has(row.listing_id)),
    [data.items, selected],
  );
  const eligibleRows = useMemo(
    () => selectedRows.filter((row) => row.proposal_eligible),
    [selectedRows],
  );
  const totalCurrent = eligibleRows.reduce(
    (sum, row) => sum + row.sale_price_krw,
    0,
  );
  const totalRecommended = eligibleRows.reduce(
    (sum, row) => sum + row.recommended_price_krw,
    0,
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
    setPreviewOpen(false);
  }

  function toggleAll() {
    setSelected(
      allSelected
        ? new Set()
        : new Set(data.items.map((row) => row.listing_id)),
    );
    setPreviewOpen(false);
  }

  const riskTabs = [
    ["", "전체"],
    ["NEGATIVE", "역마진"],
    ["BELOW_TARGET", "목표 미달"],
    ["COST_UNKNOWN", "원가 미확인"],
    ["OK", "정상"],
  ];

  return (
    <>
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="workspaceToolbar panel">
        <form className="workspaceSearch" action="/pricing" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="keyword"
              defaultValue={query.keyword}
              placeholder="SKU · 상품명 · 브랜드 · 외부상품ID 검색"
            />
          </div>
          <select name="platform" defaultValue={query.platform}>
            <option value="">전체 채널</option>
            <option value="coupang">쿠팡</option>
            <option value="smartstore">스마트스토어</option>
          </select>
          <input type="hidden" name="risk" value={query.risk} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">
            검색
          </button>
          <Link className="ghostButton" href="/pricing">
            초기화
          </Link>
        </form>

        <div className="statusTabs" aria-label="가격 위험 필터">
          {riskTabs.map(([value, label]) => (
            <Link
              key={value || "all"}
              className={`statusTab ${query.risk === value ? "statusTabActive" : ""}`}
              href={buildQuery(query, { risk: value, offset: 0 })}
            >
              {label}
            </Link>
          ))}
        </div>
      </section>

      {selected.size ? (
        <section className="pricingSelectionStack">
          <div className="selectionActionBar">
            <div className="selectionSummary">
              <strong>{selected.size}개 판매 등록 선택</strong>
              <span>
                승인 요청 가능 {eligibleRows.length}건 · 검증되지 않은 원가는 자동 제외
              </span>
            </div>
            <div className="selectionActions">
              <button
                className="primaryButton"
                type="button"
                onClick={() => setPreviewOpen((value) => !value)}
              >
                {previewOpen ? "미리보기 닫기" : "변경 미리보기"}
              </button>
              <button
                className="ghostButton"
                type="button"
                onClick={() => {
                  setSelected(new Set());
                  setPreviewOpen(false);
                }}
              >
                선택 해제
              </button>
            </div>
          </div>

          {previewOpen ? (
            <form action={createPricingPriceProposals} className="panel pricingPreviewPanel">
              <input type="hidden" name="return_to" value={buildQuery(query, {})} />
              {eligibleRows.map((row) => (
                <input
                  key={row.listing_id}
                  type="hidden"
                  name="listing_ids"
                  value={row.listing_id}
                />
              ))}

              <div className="panelHead">
                <div>
                  <span className="eyebrow">가격 변경 미리보기</span>
                  <h2>승인 요청 전 변경 미리보기</h2>
                </div>
                <span className="riskPill">외부 변경 0건</span>
              </div>

              <div className="pricingPreviewSummary">
                <div>
                  <span>승인 요청 대상</span>
                  <strong>{eligibleRows.length}건</strong>
                </div>
                <div>
                  <span>현재가 합계</span>
                  <strong>₩{won.format(totalCurrent)}</strong>
                </div>
                <div>
                  <span>권장가 합계</span>
                  <strong>₩{won.format(totalRecommended)}</strong>
                </div>
                <div>
                  <span>증가액</span>
                  <strong>₩{won.format(totalRecommended - totalCurrent)}</strong>
                </div>
              </div>

              <div className="tableWrap pricingPreviewTable">
                <table>
                  <thead>
                    <tr>
                      <th>상품 / 채널</th>
                      <th>현재가</th>
                      <th>BEP</th>
                      <th>권장가</th>
                      <th>목표가</th>
                      <th>상승률</th>
                      <th>근거</th>
                    </tr>
                  </thead>
                  <tbody>
                    {eligibleRows.map((row) => {
                      const increase =
                        row.sale_price_krw > 0
                          ? (row.recommended_price_krw - row.sale_price_krw) /
                            row.sale_price_krw
                          : 0;
                      return (
                        <tr key={row.listing_id}>
                          <td>
                            <strong>{row.product_name}</strong>
                            <small className="cellSub">
                              {row.platform} · {row.sku}
                            </small>
                          </td>
                          <td>₩{won.format(row.sale_price_krw)}</td>
                          <td>₩{won.format(row.bep_price_krw)}</td>
                          <td>₩{won.format(row.recommended_price_krw)}</td>
                          <td>
                            ₩{won.format(row.uncapped_target_price_krw)}
                            {row.recommendation_capped ? (
                              <small className="cellSub dangerText">
                                +5% 안전 상한 적용
                              </small>
                            ) : null}
                          </td>
                          <td>{pct(increase)}</td>
                          <td>
                            <small className="cellSub">
                              검증 원가 ₩{won.format(row.supply_price_krw)} +
                              배송 ₩{won.format(row.supplier_shipping_krw)}
                            </small>
                            <small className="cellSub">
                              추정 수수료 {pct(row.estimated_fee_rate)}
                            </small>
                          </td>
                        </tr>
                      );
                    })}
                    {!eligibleRows.length ? (
                      <tr>
                        <td className="emptyCell" colSpan={7}>
                          선택 항목 중 승인 요청 가능한 판매 등록이 없습니다.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                </table>
              </div>

              <div className="pricingPreviewFooter">
                <p>
                  이 버튼은 변경 제안과 승인 요청만 생성합니다. 승인 전 외부 판매가는
                  변경되지 않습니다.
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

      <section className="panel tablePanel pricingWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">검증 원가 기반 가격 관리</span>
            <h2>판매 등록 마진 현황</h2>
          </div>
          <div className="gridHeadRight">
            <div className="gridActionToolbar">
              <Link href="/products/mapping">공급처 매핑</Link>
              <Link href="/products">상품 원장</Link>
              <Link href="/inventory">재고</Link>
              <Link href="/approvals">가격 승인</Link>
            </div>
            <div className="tableHeadMeta">
              <span>검색 결과 {data.count}건</span>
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
                <th>채널 / 상품</th>
                <th>원가 검증</th>
                <th>판매가</th>
                <th>BEP</th>
                <th>공급가 + 배송</th>
                <th>추정 수수료</th>
                <th>추정 공헌이익</th>
                <th>현재 마진</th>
                <th>권장가</th>
                <th>목표가</th>
                <th>위험</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => {
                const checked = selected.has(row.listing_id);
                return (
                  <tr
                    key={row.listing_id}
                    className={checked ? "bulkSelectedRow" : ""}
                  >
                    <td className="checkCell">
                      <input
                        className="rowCheckbox"
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggle(row.listing_id)}
                        aria-label={`${row.product_name} 선택`}
                      />
                    </td>
                    <td className="productIdentityCell">
                      <strong>{row.product_name}</strong>
                      <small className="cellSub mono">{row.sku}</small>
                      <div className="channelPills">
                        <span className="channelPill">{row.platform}</span>
                        <span className="channelPill">{row.listing_status === "active" ? "활성" : row.listing_status === "paused" ? "중지" : row.listing_status}</span>
                      </div>
                    </td>
                    <td>
                      <span
                        className={
                          row.cost_verified ? "statePill" : "riskPill"
                        }
                      >
                        {costLabel(row.cost_status)}
                      </span>
                      <small className="cellSub">
                        {row.cost_verified
                          ? `${row.supplier_code} · ${row.verification_source || "검증됨"}`
                          : row.real_offer_count
                            ? `실제 오퍼 ${row.real_offer_count}개`
                            : "실제 공급처 오퍼 없음"}
                      </small>
                      {!row.cost_verified ? (
                        <Link
                          className="inlineLink"
                          href={`/products/mapping/${row.product_id}`}
                        >
                          매핑/검증 →
                        </Link>
                      ) : null}
                    </td>
                    <td>₩{won.format(row.sale_price_krw)}</td>
                    <td>
                      {row.cost_verified ? (
                        <>
                          <strong>₩{won.format(row.bep_price_krw)}</strong>
                          <small className="cellSub">수수료 포함 손익분기</small>
                        </>
                      ) : "—"}
                    </td>
                    <td>
                      {row.cost_verified ? (
                        <>
                          <strong>₩{won.format(row.supply_price_krw)}</strong>
                          <small className="cellSub">
                            + 배송 ₩{won.format(row.supplier_shipping_krw)}
                          </small>
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {pct(row.estimated_fee_rate)}
                      <small className="cellSub">
                        ₩{won.format(row.estimated_fee_krw)}
                      </small>
                    </td>
                    <td
                      className={
                        row.estimated_contribution_krw < 0 ? "dangerText" : ""
                      }
                    >
                      {row.cost_verified
                        ? `₩${won.format(row.estimated_contribution_krw)}`
                        : "—"}
                    </td>
                    <td
                      className={
                        row.estimated_margin_rate < 0 ? "dangerText" : ""
                      }
                    >
                      {row.cost_verified ? pct(row.estimated_margin_rate) : "—"}
                      {row.cost_verified ? (
                        <small className="cellSub">
                          목표 {pct(row.target_margin_rate)}
                        </small>
                      ) : null}
                    </td>
                    <td>
                      {row.recommended_price_krw ? (
                        <>
                          <strong>₩{won.format(row.recommended_price_krw)}</strong>
                          {row.recommendation_capped ? (
                            <small className="cellSub">+5% 상한 적용</small>
                          ) : null}
                        </>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td>
                      {row.uncapped_target_price_krw
                        ? `₩${won.format(row.uncapped_target_price_krw)}`
                        : "—"}
                    </td>
                    <td>
                      <span
                        className={row.risk === "OK" ? "statePill" : "riskPill"}
                      >
                        {riskLabel(row.risk)}
                      </span>
                      {row.proposal_eligible ? (
                        <small className="cellSub">가격 변경안 가능</small>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
              {!data.items.length ? (
                <tr>
                  <td className="emptyCell" colSpan={12}>
                    조건에 맞는 판매 등록이 없습니다.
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
            href={buildQuery(query, {
              offset: Math.max(0, query.offset - query.limit),
            })}
          >
            ← 이전
          </Link>
          <span>
            {data.count ? query.offset + 1 : 0}–
            {query.offset + data.items.length} / {won.format(data.count)}
          </span>
          <Link
            className={`ghostButton ${
              query.offset + data.items.length >= data.count
                ? "disabledButton"
                : ""
            }`}
            aria-disabled={
              query.offset + data.items.length >= data.count
            }
            href={buildQuery(query, {
              offset: query.offset + query.limit,
            })}
          >
            다음 →
          </Link>
        </div>
      </section>
    </>
  );
}
