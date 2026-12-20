import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type SettlementBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { MobileSettlementCards } from "@/components/mobile-workspace-cards";

const won = new Intl.NumberFormat("ko-KR");
const pct = (value: number) => `${(value * 100).toFixed(1)}%`;

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

type QueryState = {
  keyword: string;
  platform: string;
  status: string;
  risk: string;
  completeness: string;
  offset: number;
  limit: number;
};

function buildQuery(query: QueryState, patch: Partial<QueryState>) {
  const merged = { ...query, ...patch };
  const params = new URLSearchParams();
  if (merged.keyword) params.set("keyword", merged.keyword);
  if (merged.platform) params.set("platform", merged.platform);
  if (merged.status) params.set("status", merged.status);
  if (merged.risk) params.set("risk", merged.risk);
  if (merged.completeness) params.set("completeness", merged.completeness);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  const value = params.toString();
  return value ? `/settlement?${value}` : "/settlement";
}

function riskLabel(value: string) {
  if (value === "COST_GAP") return "비용 누락";
  if (value === "NEGATIVE") return "적자";
  if (value === "PROVISIONAL") return "잠정";
  if (value === "OK") return "정상";
  return value;
}

function adStatusLabel(value: string) {
  if (value === "ATTRIBUTED") return "귀속 완료";
  if (value === "NOT_RUN") return "광고 미집행 확정";
  return "미귀속";
}

function costLabel(value: string) {
  if (value === "revenue") return "매출";
  if (value === "supply_cost") return "공급가";
  if (value === "shipping_cost") return "공급처 배송비";
  if (value === "platform_fee") return "플랫폼 수수료";
  return value;
}

export default async function SettlementPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query: QueryState = {
    keyword: textParam(params.keyword),
    platform: textParam(params.platform).toLowerCase(),
    status: textParam(params.status).toLowerCase(),
    risk: textParam(params.risk).toUpperCase(),
    completeness: textParam(params.completeness).toUpperCase(),
    offset: Math.max(0, numberParam(params.offset, 0)),
    limit: Math.max(25, Math.min(200, numberParam(params.limit, 100))),
  };

  const api = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.keyword) api.set("keyword", query.keyword);
  if (query.platform) api.set("platform", query.platform);
  if (query.status) api.set("status", query.status);
  if (query.risk) api.set("risk", query.risk);
  if (query.completeness) api.set("completeness", query.completeness);

  const data = await commerceGet<SettlementBoard>(
    `/settlement?${api.toString()}`,
  );
  const m = data.metrics;

  const riskTabs = [
    ["", "전체"],
    ["COST_GAP", "비용 누락"],
    ["NEGATIVE", "적자"],
    ["PROVISIONAL", "잠정"],
    ["OK", "정상"],
  ];

  return (
    <PageShell
      eyebrow="정산 · 수익 운영"
      title="정산·실순이익센터"
      description="판매채널 정산과 실제 공급비용을 연결하고, 비용 완전성까지 확인해 기록된 순이익을 안전하게 운영합니다."
    >
      <section className="metricGrid">
        <article className="metricCard">
          <span>기록 매출</span>
          <strong>₩{won.format(m.gross_revenue_krw)}</strong>
          <small>{m.lines}개 P&amp;L 원장</small>
        </article>
        <article className="metricCard">
          <span>기록 총비용</span>
          <strong>₩{won.format(m.total_cost_krw)}</strong>
          <small>공급가·수수료·배송·광고·반품·세금</small>
        </article>
        <article className="metricCard">
          <span>기록 순이익</span>
          <strong>₩{won.format(m.net_profit_krw)}</strong>
          <small>기록비용 기준 마진 {pct(m.margin_rate)}</small>
        </article>
        <article className="metricCard">
          <span>핵심비용 완전</span>
          <strong>{pct(m.core_complete_rate)}</strong>
          <small>{m.core_complete_lines}건 완전 · {m.cost_incomplete_lines}건 누락</small>
        </article>
        <article className="metricCard">
          <span>확정 순이익</span>
          <strong>₩{won.format(m.confirmed_net_profit_krw)}</strong>
          <small>{m.finalized_lines}건 confirmed</small>
        </article>
        <article className="metricCard">
          <span>정산 원장 없음</span>
          <strong>{m.missing_settlement_items}</strong>
          <small>취소 제외 주문품목 기준</small>
        </article>
      </section>

      <section className="panel settlementTruthPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">수익 산정 기준</span>
            <h2>“순이익”과 “확정된 순이익”을 구분합니다.</h2>
          </div>
          <span className={m.finalized_lines > 0 ? "statePill" : "riskPill"}>
            확정 {m.finalized_lines}건
          </span>
        </div>
        <div className="settlementTruthGrid">
          <div>
            <span>핵심비용 완전</span>
            <strong>매출 + 공급가 + 배송비 + 수수료</strong>
            <small>네 항목에 근거가 모두 있을 때만 핵심비용 완전으로 표시합니다.</small>
          </div>
          <div>
            <span>광고비</span>
            <strong>NOT_RUN / UNATTRIBUTED / ATTRIBUTED</strong>
            <small>0원이라도 미집행 확정과 아직 미귀속 상태를 구분합니다.</small>
          </div>
          <div>
            <span>수익 계산 범위</span>
            <strong>기록된 비용 기준</strong>
            <small>원장에 실제로 연결된 비용만 차감하며, 누락 가능성은 별도 경고로 노출합니다.</small>
          </div>
          <div>
            <span>적자 우선 점검</span>
            <strong>{m.negative_lines}건 적자</strong>
            <small>비용 완전성 확인 후 적자 원장을 우선 점검합니다.</small>
          </div>
        </div>
      </section>

      {data.platforms.length ? (
        <section className="settlementPlatformGrid">
          {data.platforms.map((row) => (
            <article className="panel settlementPlatformCard" key={row.platform}>
              <div className="settlementPlatformHead">
                <div>
                  <span className="eyebrow">{row.platform}</span>
                  <h3>{row.platform === "coupang" ? "쿠팡" : row.platform === "smartstore" ? "스마트스토어" : row.platform}</h3>
                </div>
                <span className={row.net_profit_krw < 0 ? "riskPill" : "statePill"}>
                  {pct(row.margin_rate)}
                </span>
              </div>
              <div className="settlementPlatformFacts">
                <div><span>매출</span><strong>₩{won.format(row.gross_revenue_krw)}</strong></div>
                <div><span>비용</span><strong>₩{won.format(row.total_cost_krw)}</strong></div>
                <div><span>순이익</span><strong className={row.net_profit_krw < 0 ? "dangerText" : ""}>₩{won.format(row.net_profit_krw)}</strong></div>
              </div>
              <small className="cellSub">
                원장 {row.lines}건 · 비용누락 {row.cost_incomplete_lines}건 · 적자 {row.negative_lines}건
              </small>
            </article>
          ))}
        </section>
      ) : null}

      <section className="panel settlementCostPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">기록된 비용 구성</span>
            <h2>비용 구성</h2>
          </div>
          <span className="muted">광고비 귀속 원장 {m.ad_attributed_lines}건</span>
        </div>
        <div className="costGrid">
          <div><span>공급가</span><strong>₩{won.format(m.supply_cost_krw)}</strong></div>
          <div><span>플랫폼 수수료</span><strong>₩{won.format(m.platform_fee_krw)}</strong></div>
          <div><span>공급처 배송비</span><strong>₩{won.format(m.shipping_cost_krw)}</strong></div>
          <div><span>광고비</span><strong>₩{won.format(m.ad_cost_krw)}</strong></div>
          <div><span>반품비</span><strong>₩{won.format(m.return_cost_krw)}</strong></div>
          <div><span>세금비용</span><strong>₩{won.format(m.tax_cost_krw)}</strong></div>
          <div><span>기타비용</span><strong>₩{won.format(m.other_cost_krw)}</strong></div>
        </div>
      </section>

      <div className="operatorWorkspaceGrid operatorSettlementGrid">
      <section className="workspaceToolbar panel settlementToolbar" aria-label="정산 검색·위험 필터">
        <form className="workspaceSearch settlementSearch" action="/settlement" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="keyword"
              defaultValue={query.keyword}
              placeholder="주문번호 · SKU · 상품명 · 외부 Item ID 검색"
            />
          </div>
          <select name="platform" defaultValue={query.platform}>
            <option value="">전체 채널</option>
            <option value="coupang">쿠팡</option>
            <option value="smartstore">스마트스토어</option>
          </select>
          <select name="status" defaultValue={query.status}>
            <option value="">전체 정산상태</option>
            <option value="settled">정산 완료</option>
            <option value="provisional">잠정</option>
            <option value="estimated">추정</option>
            <option value="adjusted">조정됨</option>
          </select>
          <select name="completeness" defaultValue={query.completeness}>
            <option value="">전체 비용완전성</option>
            <option value="COMPLETE">핵심비용 완전</option>
            <option value="INCOMPLETE">비용 누락</option>
          </select>
          <input type="hidden" name="risk" value={query.risk} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">검색</button>
          <Link className="ghostButton" href="/settlement">초기화</Link>
        </form>

        <div className="statusTabs" aria-label="정산 위험 필터">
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

      <section className="panel tablePanel settlementWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">주문 품목 손익 원장</span>
            <h2>실순이익 운영 원장</h2>
          </div>
          <div className="gridHeadRight">
            <div className="gridActionToolbar">
              <Link href="/orders">주문</Link>
              <Link href="/fulfillment">발주·배송</Link>
              <Link href="/growth">성장/귀속</Link>
              <Link href="/operations">운영 관제</Link>
            </div>
            <div className="tableHeadMeta">
              <span>검색 결과 {data.count}건</span>
              <span>현재 페이지 {data.items.length}건</span>
            </div>
          </div>
        </div>

        <MobileSettlementCards items={data.items} />
        <div className="tableWrap mobileCardsTableFallback">
          <table>
            <thead>
              <tr>
                <th>채널 / 주문</th>
                <th>상품</th>
                <th>매출</th>
                <th>공급가</th>
                <th>수수료</th>
                <th>배송</th>
                <th>광고·반품·세금</th>
                <th>총비용</th>
                <th>순이익</th>
                <th>마진</th>
                <th>비용 완전성</th>
                <th>위험 / 상태</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.settlement_line_id}>
                  <td>
                    <strong>{row.platform}</strong>
                    <Link className="rowLink" href={`/orders?selected=${row.order_id}`}>
                      <small className="cellSub mono">{row.external_order_id}</small>
                    </Link>
                    <small className="cellSub">{koStatus(row.order_status)}</small>
                  </td>
                  <td className="productIdentityCell">
                    {row.product_id ? (
                      <Link className="rowLink" href={`/products?selected=${row.product_id}`}>
                        <strong>{row.product_name || "상품명 미확인"}</strong>
                        <small className="cellSub mono">{row.sku || row.external_item_id}</small>
                      </Link>
                    ) : (
                      <>
                        <strong>{row.product_name || "상품명 미확인"}</strong>
                        <small className="cellSub mono">{row.sku || row.external_item_id}</small>
                      </>
                    )}
                    <small className="cellSub">수량 {row.quantity} · {row.supplier_code || "공급처 미확인"}</small>
                  </td>
                  <td>₩{won.format(row.gross_revenue_krw)}</td>
                  <td>
                    ₩{won.format(row.supply_cost_krw)}
                    <small className="cellSub">{row.supply_cost_known ? "근거 있음" : "근거 부족"}</small>
                  </td>
                  <td>
                    ₩{won.format(row.platform_fee_krw)}
                    <small className="cellSub">{row.channel_settlement_linked ? "채널정산 연결" : row.platform_fee_known ? "원장 금액" : "근거 부족"}</small>
                  </td>
                  <td>
                    ₩{won.format(row.shipping_cost_krw)}
                    <small className="cellSub">{row.shipping_cost_known ? "근거 있음" : "근거 부족"}</small>
                  </td>
                  <td>
                    ₩{won.format(row.ad_cost_krw + row.return_cost_krw + row.tax_cost_krw)}
                    <small className="cellSub">
                      광고 {won.format(row.ad_cost_krw)} · 반품 {won.format(row.return_cost_krw)} · 세금 {won.format(row.tax_cost_krw)} · 기타 {won.format(row.other_cost_krw)}
                    </small>
                    <small className="cellSub">
                      광고: {adStatusLabel(row.ad_cost_status)}
                    </small>
                  </td>
                  <td>₩{won.format(row.total_cost_krw)}</td>
                  <td className={row.net_profit_krw < 0 ? "dangerText" : ""}>
                    ₩{won.format(row.net_profit_krw)}
                  </td>
                  <td>{pct(row.margin_rate)}</td>
                  <td>
                    <span className={row.core_cost_complete ? "statePill" : "riskPill"}>
                      {row.core_cost_complete ? "핵심비용 완전" : "비용 누락"}
                    </span>
                    {row.missing_costs.length ? (
                      <small className="cellSub">
                        누락: {row.missing_costs.map(costLabel).join(", ")}
                      </small>
                    ) : (
                      <small className="cellSub">
                        {row.is_finalized ? "확정 손익" : koStatus(row.profit_confidence)}
                      </small>
                    )}
                  </td>
                  <td>
                    <span className={row.risk === "OK" ? "statePill" : "riskPill"}>
                      {riskLabel(row.risk)}
                    </span>
                    <small className="cellSub">
                      {koStatus(row.status)} · {row.settlement_stage === "confirmed" ? "확정" : "추정"}
                    </small>
                  </td>
                </tr>
              ))}
              {!data.items.length ? (
                <tr>
                  <td className="emptyCell" colSpan={12}>
                    조건에 맞는 정산 원장이 없습니다.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="tablePager">
          <Link
            className={"ghostButton " + (query.offset <= 0 ? "disabledButton" : "")}
            aria-disabled={query.offset <= 0}
            href={buildQuery(query, {
              offset: Math.max(0, query.offset - query.limit),
            })}
          >
            ← 이전
          </Link>
          <span>
            {data.count ? query.offset + 1 : 0}–{query.offset + data.items.length} / {won.format(data.count)}
          </span>
          <Link
            className={
              "ghostButton " +
              (query.offset + data.items.length >= data.count ? "disabledButton" : "")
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
    </PageShell>
  );
}
