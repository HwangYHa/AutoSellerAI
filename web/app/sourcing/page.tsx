import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  commerceWrite,
  type SourcingProviderStatus,
  type SourcingSearchResult,
} from "@/lib/api";
import { importSourcingProduct } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback: number) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function providerBadge(configured: boolean) {
  return configured ? "연결됨" : "설정 필요";
}

export default async function SourcingPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const keyword = textParam(params.keyword);
  const minPrice = Math.max(0, numberParam(params.min_price, 3000));
  const moq = Math.max(1, numberParam(params.moq, 1));
  const limit = Math.max(5, Math.min(50, numberParam(params.limit, 20)));
  const trendDays = Math.max(30, Math.min(1825, numberParam(params.trend_days, 365)));
  const error = textParam(params.error);

  const provider = await commerceGet<SourcingProviderStatus>("/sourcing/status");
  let data: SourcingSearchResult | null = null;
  let searchError = "";

  if (keyword) {
    try {
      data = await commerceWrite<SourcingSearchResult>("/sourcing/search", {
        keyword,
        suppliers: [],
        min_price: minPrice,
        moq,
        limit_per_supplier: limit,
        trend_days: trendDays,
      });
    } catch (err) {
      searchError = err instanceof Error ? err.message : "통합 소싱 검색 실패";
    }
  }

  const trend = data?.datalab;
  const kw = data?.keyword_tool;

  return (
    <PageShell
      eyebrow="상품 발굴 · 수요 검증 · 공급처 비교"
      title="상품 소싱 인텔리전스"
      description="도매꾹·도매매·온채널·오너클랜 상품을 한 번에 검색하고, 네이버 검색 관심도와 월간 검색량을 함께 보며 소싱 우선순위를 결정합니다."
    >
      {error || searchError ? (
        <div className="errorBanner">{error || searchError}</div>
      ) : null}

      <section className="metricGrid">
        <article className="metricCard">
          <span>공급처 연결</span>
          <strong>{provider.suppliers_configured}/{provider.suppliers.length}</strong>
          <small>통합 공급처 검색</small>
        </article>
        <article className="metricCard">
          <span>네이버 데이터랩</span>
          <strong>{providerBadge(provider.naver_datalab.configured)}</strong>
          <small>기간 최고 100 기준 관심도</small>
        </article>
        <article className="metricCard">
          <span>검색광고 키워드 도구</span>
          <strong>{providerBadge(provider.naver_searchads.configured)}</strong>
          <small>월간 PC·모바일 검색수</small>
        </article>
        <article className="metricCard">
          <span>소싱 후보</span>
          <strong>{data?.count ?? 0}</strong>
          <small>현재 검색 결과</small>
        </article>
        <article className="metricCard">
          <span>소싱 점수</span>
          <strong>{data ? data.score.score.toFixed(1) : "—"}</strong>
          <small>수요+추세+공급 가능성</small>
        </article>
      </section>

      <section className="panel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">통합 검색</span>
            <h2>키워드 하나로 수요와 공급을 동시에 확인</h2>
          </div>
          <Link className="ghostButton" href="/integrations">연동 설정 확인</Link>
        </div>
        <form className="workspaceSearch sourcingSearch" action="/sourcing" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input name="keyword" defaultValue={keyword} placeholder="예: 무선 청소기, 캠핑 랜턴" />
          </div>
          <input name="min_price" type="number" min="0" defaultValue={minPrice} aria-label="최소 공급가" />
          <input name="moq" type="number" min="1" defaultValue={moq} aria-label="최대 MOQ 기준" />
          <select name="limit" defaultValue={String(limit)} aria-label="공급처별 결과 수">
            {[10, 20, 30, 50].map((value) => <option key={value} value={value}>공급처별 {value}개</option>)}
          </select>
          <select name="trend_days" defaultValue={String(trendDays)} aria-label="트렌드 조회 기간">
            <option value="90">최근 3개월</option>
            <option value="180">최근 6개월</option>
            <option value="365">최근 1년</option>
            <option value="730">최근 2년</option>
          </select>
          <button className="primaryButton" type="submit">통합 분석</button>
        </form>
      </section>

      {data ? (
        <>
          <section className="twoCol">
            <article className="panel">
              <span className="eyebrow">네이버 데이터랩</span>
              <h2>검색 관심도·계절성</h2>
              {trend?.available ? (
                <div className="sourceInsightGrid">
                  <div><span>최근 평균</span><strong>{trend.recent_average?.toFixed(1)}</strong></div>
                  <div><span>최신 관심도</span><strong>{trend.latest?.toFixed(1)}</strong></div>
                  <div><span>직전 대비 추세</span><strong>{(trend.momentum ?? 0) >= 0 ? "+" : ""}{trend.momentum?.toFixed(1)}</strong></div>
                  <div><span>현재 계절 적합도</span><strong>{trend.current_season_fit?.toFixed(1) ?? "—"}</strong></div>
                  <div><span>계절성 강도</span><strong>{trend.seasonality_label || "—"}</strong></div>
                  <div><span>최고 관심 시점</span><strong>{trend.peak_period || "—"}</strong></div>
                  <div><span>측정 기준</span><strong>최고값=100</strong></div>
                </div>
              ) : (
                <div className="noticeBanner">{trend?.reason || "데이터랩 연결이 필요합니다."}</div>
              )}
              <p className="muted">{data.measurement_note.datalab}</p>
            </article>

            <article className="panel">
              <span className="eyebrow">네이버 검색광고 키워드 도구</span>
              <h2>실제 검색 규모·연관 키워드</h2>
              {kw?.available ? (
                <div className="sourceInsightGrid">
                  <div><span>월간 PC</span><strong>{won.format(kw.monthly_pc)}</strong></div>
                  <div><span>월간 모바일</span><strong>{won.format(kw.monthly_mobile)}</strong></div>
                  <div><span>월간 합계</span><strong>{won.format(kw.monthly_total)}</strong></div>
                  <div><span>경쟁도</span><strong>{kw.competition || "—"}</strong></div>
                </div>
              ) : (
                <div className="noticeBanner">{kw?.reason || "검색광고 API 연결이 필요합니다."}</div>
              )}
              <p className="muted">{data.measurement_note.keyword_tool}</p>
            </article>
          </section>

          <section className="panel sourcingScorePanel">
            <div className="panelHead">
              <div>
                <span className="eyebrow">소싱 판단</span>
                <h2>{data.keyword} · 종합 {data.score.score.toFixed(1)}점</h2>
              </div>
              <strong className="roadmapPercent">{data.score.score.toFixed(1)}</strong>
            </div>
            <div className="sourceInsightGrid">
              <div><span>검색 규모</span><strong>{data.score.volume_score.toFixed(1)}</strong></div>
              <div><span>최근 관심도</span><strong>{data.score.trend_score.toFixed(1)}</strong></div>
              <div><span>상승 추세</span><strong>{data.score.momentum_score.toFixed(1)}</strong></div>
              <div><span>계절 적합도</span><strong>{data.score.seasonality_score.toFixed(1)}</strong></div>
              <div><span>경쟁 유리도</span><strong>{data.score.competition_score.toFixed(1)}</strong></div>
              <div><span>공급 가능성</span><strong>{data.score.supply_score.toFixed(1)}</strong></div>
            </div>
            <div className="sourcingDecision">
              <span>판정</span>
              <strong>{data.score.recommendation}</strong>
            </div>
            <p className="muted">{data.score.method}</p>
          </section>


          <section className="panel tablePanel sourcingMeasureTable">
            <div className="panelHead">
              <div>
                <span className="eyebrow">측정 기준</span>
                <h2>소싱 판단에 사용하는 외부 데이터</h2>
              </div>
              <span className="muted">수요 규모와 방향을 서로 다른 지표로 교차검증</span>
            </div>
            <div className="tableWrap">
              <table>
                <thead>
                  <tr><th>도구</th><th>주요 확인 지표</th><th>측정 기준</th><th>활용 목적</th></tr>
                </thead>
                <tbody>
                  <tr>
                    <td><strong>네이버 데이터랩</strong></td>
                    <td>검색어 트렌드 · 관심도 변화 · 계절성</td>
                    <td>조회 기간 내 최고값을 100으로 한 상대값</td>
                    <td>시기별 관심도, 상승·하락 추세, 성수기 접근 여부 판단</td>
                  </tr>
                  <tr>
                    <td><strong>네이버 검색광고 키워드 도구</strong></td>
                    <td>월간 검색수 · 연관 키워드 · 광고 경쟁도</td>
                    <td>최근 월간 PC/모바일 검색량과 키워드 경쟁 지표</td>
                    <td>실제 검색 규모와 키워드 확장성, 광고 경쟁 강도 확인</td>
                  </tr>
                  <tr>
                    <td><strong>공급처 통합 검색</strong></td>
                    <td>공급가 · 배송비 · 재고 · MOQ · 공급 안정성</td>
                    <td>연결된 도매 공급처의 현재 조회값</td>
                    <td>실제 판매 가능성, 원가 경쟁력, 발주 리스크 확인</td>
                  </tr>
                  <tr>
                    <td><strong>AutoSellerAI 수익 계산</strong></td>
                    <td>권장 시작가 · 예상 공헌이익 · 예상 마진</td>
                    <td>공급가+배송비+판매채널 수수료+목표마진 기준</td>
                    <td>검색 수요가 있어도 이익이 남지 않는 상품을 사전에 제외</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          {kw?.related?.length ? (
            <section className="panel tablePanel">
              <div className="panelHead">
                <div><span className="eyebrow">키워드 확장</span><h2>연관 키워드 상위 검색량</h2></div>
              </div>
              <div className="tableWrap">
                <table>
                  <thead><tr><th>키워드</th><th>월간 PC</th><th>월간 모바일</th><th>월간 합계</th><th>경쟁도</th></tr></thead>
                  <tbody>
                    {kw.related.slice(0, 12).map((row) => (
                      <tr key={row.keyword}>
                        <td><Link href={`/sourcing?keyword=${encodeURIComponent(row.keyword)}`}><strong>{row.keyword}</strong></Link></td>
                        <td>{won.format(row.monthly_pc)}</td>
                        <td>{won.format(row.monthly_mobile)}</td>
                        <td><strong>{won.format(row.monthly_total)}</strong></td>
                        <td>{row.competition || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ) : null}

          <section className="panel tablePanel">
            <div className="panelHead">
              <div>
                <span className="eyebrow">공급처 통합 결과</span>
                <h2>공급가·배송비·재고·MOQ 비교</h2>
              </div>
              <span className="muted">{data.count}개 후보</span>
            </div>
            <div className="tableWrap">
              <table>
                <thead>
                  <tr>
                    <th>점수</th><th>공급처 / 상품</th><th>공급가</th><th>배송비</th>
                    <th>재고</th><th>MOQ</th><th>권장 시작가</th><th>예상 공헌이익</th><th>예상 마진</th><th>가져오기</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => (
                    <tr key={`${row.supplier_id}:${row.source_id}`}>
                      <td><span className={row.sourcing_score >= 70 ? "statePill" : "riskPill"}>{row.sourcing_score.toFixed(1)}</span></td>
                      <td>
                        <strong>{row.name}</strong>
                        <small className="cellSub">{row.supplier_name} · {row.source_id} · {row.origin || "원산지 미확인"}</small>
                      </td>
                      <td>₩{won.format(row.supply_price)}</td>
                      <td>₩{won.format(row.shipping_fee)}</td>
                      <td>{won.format(row.stock)}</td>
                      <td>{row.moq}</td>
                      <td><strong>₩{won.format(row.suggested_sale_price)}</strong></td>
                      <td>₩{won.format(row.estimated_contribution_krw)}</td>
                      <td>{row.estimated_margin_rate.toFixed(1)}%</td>
                      <td>
                        <form action={importSourcingProduct} className="inlineActionForm">
                          <input type="hidden" name="source" value={row.supplier_id} />
                          <input type="hidden" name="source_id" value={row.source_id} />
                          <input type="hidden" name="keyword" value={data.keyword} />
                          <input type="hidden" name="ai_enhance" value="1" />
                          <input type="number" name="sell_price" min="100" step="100" defaultValue={row.suggested_sale_price || 100} aria-label="초기 판매가" />
                          <button className="primaryButton" type="submit">통합 상품으로 가져오기</button>
                        </form>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel accentPanel">
            <span className="eyebrow">연결 흐름</span>
            <h2>소싱 이후 데이터가 끊기지 않습니다</h2>
            <div className="pipeline">
              <span>상품 소싱</span><i>→</i><span>통합 상품</span><i>→</i><span>공급처 매핑</span>
              <i>→</i><span>가격·마진</span><i>→</i><span>재고</span><i>→</i><span>판매채널 등록</span>
              <i>→</i><span>주문</span><i>→</i><span>정산·수익</span>
            </div>
          </section>
        </>
      ) : (
        <section className="panel placeholderCard">
          <h3>검색어를 입력하면 소싱 후보와 수요 신호를 함께 분석합니다.</h3>
          <p>네이버 데이터랩은 관심도의 방향과 계절성을, 검색광고 키워드 도구는 실제 검색 규모를 보완하는 지표로 사용합니다.</p>
        </section>
      )}
    </PageShell>
  );
}
