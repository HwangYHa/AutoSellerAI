import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type IntegrationBoard } from "@/lib/api";
import { importSourcingCandidate } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

type SourcingData = {
  ok: boolean;
  keyword: string;
  registered_suppliers: Array<{ supplier_id: string; display_name: string; available: boolean }>;
  selected_suppliers: string[];
  supplier_result_count: number;
  supplier_summary: { connected: number; searched: number; median_landed_cost_krw: number };
  market: {
    score: number;
    demand_score: number;
    trend_score: number;
    competition_penalty: number;
    signals_available: number;
  };
  naver_trend: {
    configured: boolean;
    available: boolean;
    source?: string;
    basis?: string;
    avg_ratio?: number;
    recent_ratio?: number;
    peak_ratio?: number;
    momentum_pct?: number;
    trend_score?: number;
    error?: string;
    points: Array<{ period: string; ratio: number }>;
  };
  naver_keyword: {
    configured: boolean;
    available: boolean;
    source?: string;
    basis?: string;
    monthly_pc?: number;
    monthly_mobile?: number;
    monthly_total?: number;
    competition?: string;
    demand_score?: number;
    error?: string;
    related_keywords: Array<{
      keyword: string;
      monthly_pc: number;
      monthly_mobile: number;
      monthly_total: number;
      competition: string;
      monthly_avg_pc_clicks: number;
      monthly_avg_mobile_clicks: number;
    }>;
  };
  items: Array<{
    supplier_id: string;
    supplier_name: string;
    supplier_product_id: string;
    source_url: string;
    name: string;
    supply_price_krw: number;
    shipping_fee_krw: number;
    landed_cost_krw: number;
    retail_price_krw: number;
    stock_qty: number;
    moq: number;
    lead_time_days: number;
    category: string;
    brand: string;
    origin: string;
    image_url: string;
    image_count: number;
    sourcing_score: number;
  }>;
  measurement: Array<{ tool: string; metric: string; basis: string; purpose: string }>;
};

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function intParam(value: string | string[] | undefined, fallback: number) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? Math.trunc(parsed) : fallback;
}

function initialSalePrice(landed: number) {
  if (!landed) return 10000;
  const target = landed / Math.max(1 - 0.25 - 0.11, 0.3);
  return Math.max(100, Math.ceil(target / 100) * 100);
}

function trendClass(value: number | undefined) {
  const v = Number(value || 0);
  if (v >= 10) return "statePill";
  if (v <= -10) return "riskPill";
  return "neutralPill";
}

export default async function SourcingPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const keyword = textParam(params.keyword);
  const suppliers = textParam(params.suppliers);
  const minPrice = Math.max(0, intParam(params.min_price, 3000));
  const limit = Math.max(5, Math.min(50, intParam(params.limit, 20)));
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const integrations = await commerceGet<IntegrationBoard>("/integrations");
  let data: SourcingData | null = null;
  let fetchError = "";

  if (keyword) {
    const qs = new URLSearchParams({
      keyword,
      min_price: String(minPrice),
      limit_per_supplier: String(limit),
      include_market_signals: "true",
    });
    if (suppliers) qs.set("suppliers", suppliers);
    try {
      data = await commerceGet<SourcingData>("/sourcing/intelligence?" + qs.toString());
    } catch (err) {
      fetchError = err instanceof Error ? err.message : "소싱 데이터를 불러오지 못했습니다.";
    }
  }

  return (
    <PageShell
      eyebrow="상품 발굴 · 수요 검증 · 공급처 비교"
      title="상품 소싱 인텔리전스"
      description="8501의 통합 상품 소싱 흐름을 Commerce OS로 옮겨, 네이버 검색 수요와 공급처 원가·재고를 한 화면에서 비교하고 통합 상품으로 연결합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error || fetchError ? <div className="errorBanner">{error || fetchError}</div> : null}

      <section className="sourcingHero">
        <div>
          <span className="eyebrow">SOURCING INTELLIGENCE</span>
          <h2>검색 수요 → 공급 가능성 → 상품 원장까지 한 흐름</h2>
          <p>
            네이버 트렌드의 상대 관심도와 검색광고 키워드 도구의 월간 검색량을 분리해 해석하고,
            도매꾹·도매매·온채널·오너클랜의 공급가·배송비·재고·MOQ와 함께 후보를 평가합니다.
          </p>
        </div>
        <div className="sourcingHeroFlow">
          <span>시장 수요</span><i>→</i><span>공급처 비교</span><i>→</i><span>상품 가져오기</span><i>→</i><span>가격·재고·판매</span>
        </div>
      </section>

      <section className="metricGrid sourcingMetricGrid">
        <article className="metricCard">
          <span>연결된 공급처</span>
          <strong>{integrations.metrics.suppliers_configured}/{integrations.metrics.suppliers}</strong>
          <small>소싱 검색 가능 공급처</small>
        </article>
        <article className="metricCard">
          <span>판매채널</span>
          <strong>{integrations.metrics.marketplaces_configured}/{integrations.metrics.marketplaces}</strong>
          <small>가져온 상품의 후속 판매 연결</small>
        </article>
        <article className="metricCard">
          <span>시장 수요 점수</span>
          <strong>{data ? data.market.score.toFixed(1) : "—"}</strong>
          <small>검색량·추이·경쟁도 종합</small>
        </article>
        <article className="metricCard">
          <span>공급처 검색 결과</span>
          <strong>{data ? data.supplier_result_count : 0}</strong>
          <small>현재 키워드 후보</small>
        </article>
        <article className="metricCard">
          <span>중앙 조달원가</span>
          <strong>{data?.supplier_summary.median_landed_cost_krw ? "₩" + won.format(data.supplier_summary.median_landed_cost_krw) : "—"}</strong>
          <small>공급가 + 공급처 배송비</small>
        </article>
      </section>

      <section className="panel sourcingSearchPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">통합 검색</span>
            <h2>상품 키워드 하나로 시장과 공급처를 동시에 확인</h2>
          </div>
        </div>
        <form className="sourcingSearchForm" action="/sourcing" method="get">
          <label>
            <span>검색어</span>
            <input name="keyword" defaultValue={keyword} placeholder="예: 차량용 청소기, 캠핑 랜턴, 여성 원피스" required />
          </label>
          <label>
            <span>공급처</span>
            <select name="suppliers" defaultValue={suppliers}>
              <option value="">연결된 공급처 전체</option>
              <option value="domeggook">도매꾹</option>
              <option value="domemai">도매매</option>
              <option value="onchannel">온채널</option>
              <option value="ownerclan">오너클랜</option>
              <option value="domeggook,domemai,onchannel,ownerclan">4개 공급처 전체</option>
            </select>
          </label>
          <label>
            <span>최소 공급가</span>
            <input name="min_price" type="number" min="0" step="1000" defaultValue={minPrice} />
          </label>
          <label>
            <span>공급처별 결과 수</span>
            <select name="limit" defaultValue={String(limit)}>
              <option value="10">10개</option>
              <option value="20">20개</option>
              <option value="30">30개</option>
              <option value="50">50개</option>
            </select>
          </label>
          <button className="primaryButton" type="submit">🔎 통합 분석</button>
          <Link className="ghostButton" href="/sourcing">초기화</Link>
        </form>
      </section>

      {data ? (
        <>
          <section className="twoCol sourcingSignals">
            <article className="panel">
              <div className="panelHead">
                <div>
                  <span className="eyebrow">네이버 데이터랩</span>
                  <h2>검색 관심도 추이</h2>
                </div>
                {data.naver_trend.available ? (
                  <span className={trendClass(data.naver_trend.momentum_pct)}>
                    최근 변화 {Number(data.naver_trend.momentum_pct || 0) >= 0 ? "+" : ""}
                    {Number(data.naver_trend.momentum_pct || 0).toFixed(1)}%
                  </span>
                ) : <span className="riskPill">연동 필요</span>}
              </div>
              {data.naver_trend.available ? (
                <>
                  <div className="signalFacts">
                    <div><span>최근 상대지수</span><strong>{data.naver_trend.recent_ratio?.toFixed(1)}</strong></div>
                    <div><span>기간 평균</span><strong>{data.naver_trend.avg_ratio?.toFixed(1)}</strong></div>
                    <div><span>최고값</span><strong>{data.naver_trend.peak_ratio?.toFixed(1)}</strong></div>
                  </div>
                  <div className="trendBars">
                    {data.naver_trend.points.slice(-12).map((point) => (
                      <div className="trendBarItem" key={point.period} title={point.period + " · " + point.ratio}>
                        <span style={{ height: Math.max(4, Number(point.ratio || 0)) + "%" }} />
                        <small>{point.period.slice(5, 7)}월</small>
                      </div>
                    ))}
                  </div>
                  <p className="muted">{data.naver_trend.basis}</p>
                </>
              ) : (
                <div className="emptyState">
                  <strong>검색어 트렌드 API 설정이 필요합니다.</strong>
                  <p>{data.naver_trend.error}</p>
                </div>
              )}
            </article>

            <article className="panel">
              <div className="panelHead">
                <div>
                  <span className="eyebrow">네이버 검색광고 키워드 도구</span>
                  <h2>월간 검색 규모·경쟁도</h2>
                </div>
                {data.naver_keyword.available ? <span className="statePill">{data.naver_keyword.competition || "경쟁도 미확인"}</span> : <span className="riskPill">연동 필요</span>}
              </div>
              {data.naver_keyword.available ? (
                <>
                  <div className="signalFacts">
                    <div><span>PC 검색</span><strong>{won.format(data.naver_keyword.monthly_pc || 0)}</strong></div>
                    <div><span>모바일 검색</span><strong>{won.format(data.naver_keyword.monthly_mobile || 0)}</strong></div>
                    <div><span>월간 합계</span><strong>{won.format(data.naver_keyword.monthly_total || 0)}</strong></div>
                  </div>
                  <p className="muted">{data.naver_keyword.basis}</p>
                  <div className="relatedKeywordList">
                    {data.naver_keyword.related_keywords.slice(0, 8).map((row) => (
                      <Link href={"/sourcing?keyword=" + encodeURIComponent(row.keyword)} key={row.keyword}>
                        <span>{row.keyword}</span><strong>{won.format(row.monthly_total)}</strong>
                      </Link>
                    ))}
                  </div>
                </>
              ) : (
                <div className="emptyState">
                  <strong>검색광고 API 키 설정이 필요합니다.</strong>
                  <p>{data.naver_keyword.error}</p>
                </div>
              )}
            </article>
          </section>

          <section className="panel tablePanel sourcingMeasurement">
            <div className="panelHead">
              <div><span className="eyebrow">측정 기준</span><h2>소싱 판단에 사용하는 신호</h2></div>
              <span className="muted">지표를 서로 환산하지 않고 독립 신호로 사용</span>
            </div>
            <div className="tableWrap">
              <table>
                <thead><tr><th>도구</th><th>주요 확인 지표</th><th>측정 기준</th><th>활용 목적</th></tr></thead>
                <tbody>
                  {data.measurement.map((row) => (
                    <tr key={row.tool}><td><strong>{row.tool}</strong></td><td>{row.metric}</td><td>{row.basis}</td><td>{row.purpose}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel tablePanel sourcingResults">
            <div className="panelHead">
              <div>
                <span className="eyebrow">공급처 후보</span>
                <h2>“{data.keyword}” 소싱 후보 {data.items.length}개</h2>
              </div>
              <span className="muted">수요 + 조달비 + 재고 + 공급처 신뢰도 종합 점수</span>
            </div>
            <div className="tableWrap">
              <table>
                <thead>
                  <tr>
                    <th>점수</th><th>공급처 / 상품</th><th>공급가</th><th>배송비</th><th>조달원가</th>
                    <th>재고</th><th>MOQ</th><th>출고</th><th>초기 판매가</th><th>가져오기</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => {
                    const salePrice = initialSalePrice(row.landed_cost_krw);
                    return (
                      <tr key={row.supplier_id + ":" + row.supplier_product_id}>
                        <td><span className={row.sourcing_score >= 70 ? "statePill" : row.sourcing_score < 45 ? "riskPill" : "neutralPill"}>{row.sourcing_score.toFixed(1)}</span></td>
                        <td className="productIdentityCell">
                          <strong>{row.name}</strong>
                          <small className="cellSub">{row.supplier_name} · {row.supplier_product_id}</small>
                          <small className="cellSub">{row.brand || "브랜드 미확인"} · {row.origin || "원산지 미확인"}</small>
                          {row.source_url ? <a className="inlineLink" href={row.source_url} target="_blank" rel="noreferrer">공급처 원문 ↗</a> : null}
                        </td>
                        <td>₩{won.format(row.supply_price_krw)}</td>
                        <td>₩{won.format(row.shipping_fee_krw)}</td>
                        <td><strong>₩{won.format(row.landed_cost_krw)}</strong></td>
                        <td>{row.stock_qty ? won.format(row.stock_qty) : "미확인/무한"}</td>
                        <td>{row.moq}</td>
                        <td>{row.lead_time_days ? row.lead_time_days + "일" : "—"}</td>
                        <td>₩{won.format(salePrice)}</td>
                        <td>
                          <form action={importSourcingCandidate} className="inlineImportForm">
                            <input type="hidden" name="source" value={row.supplier_id} />
                            <input type="hidden" name="source_id" value={row.supplier_product_id} />
                            <input type="hidden" name="keyword" value={data.keyword} />
                            <input type="hidden" name="sell_price" value={salePrice} />
                            <input type="hidden" name="ai_enhance" value="true" />
                            <button className="primaryButton" type="submit">상품으로 가져오기</button>
                          </form>
                        </td>
                      </tr>
                    );
                  })}
                  {!data.items.length ? (
                    <tr><td colSpan={10}><div className="emptyState"><strong>공급처 검색 결과가 없습니다.</strong><p>공급처 연결 상태와 검색어·최소 공급가 조건을 확인해주세요.</p></div></td></tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <section className="panel sourcingEmpty">
          <h2>검색어를 입력하면 3가지 데이터를 동시에 비교합니다.</h2>
          <div className="placeholderGrid">
            <div className="placeholderCard"><h3>📈 시장 관심도</h3><p>네이버 검색어 트렌드로 상승·하락과 계절성을 확인합니다.</p></div>
            <div className="placeholderCard"><h3>🔎 실제 검색 규모</h3><p>검색광고 키워드 도구로 월간 PC·모바일 검색량과 연관 키워드를 확인합니다.</p></div>
            <div className="placeholderCard"><h3>📦 공급 가능성</h3><p>공급가·배송비·재고·MOQ를 비교한 뒤 통합 상품으로 바로 연결합니다.</p></div>
          </div>
        </section>
      )}
    </PageShell>
  );
}
