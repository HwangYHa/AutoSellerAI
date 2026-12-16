import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type Collection,
  type GrowthBoard,
  type ProductRow,
} from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { buildGrowthPlan, createGrowthCampaign } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export default async function GrowthPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const productId = Math.max(0, numberParam(params.product_id, 0));
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const products = await commerceGet<Collection<ProductRow>>("/products?limit=200");
  const board = await commerceGet<GrowthBoard>(
    productId > 0 ? `/growth?product_id=${productId}&limit=100` : "/growth?limit=100",
  );

  return (
    <PageShell
      eyebrow="상품 성장 · 콘텐츠 · 수익 학습"
      title="성장 허브"
      description="상품 상세자산 → Threads 콘텐츠 → 추적 링크 → 예약 게시 → 클릭·주문귀속·순이익 학습을 같은 상품과 campaign_key 기준으로 연결합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="metricGrid">
        <article className="metricCard"><span>성장 캠페인</span><strong>{board.metrics.workflows}</strong><small>선택 상품/전체 기준</small></article>
        <article className="metricCard"><span>Threads 초안</span><strong>{board.metrics.drafts}</strong><small>캠페인 연결 초안</small></article>
        <article className="metricCard"><span>게시 완료</span><strong>{board.metrics.published}</strong><small>Threads 발행</small></article>
        <article className="metricCard"><span>귀속 주문</span><strong>{board.metrics.attributed_orders}</strong><small>campaign_key 귀속</small></article>
        <article className="metricCard"><span>귀속 매출</span><strong>₩{won.format(board.metrics.attributed_revenue)}</strong><small>수익 학습 입력</small></article>
      </section>

      <section className="panel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">상품 연결</span>
            <h2>통합 상품을 성장 캠페인으로 연결</h2>
          </div>
          <div className="panelHeadActions">\n            {productId ? <Link className="ghostButton" href={`/products?selected=${productId}`}>상품 상세로</Link> : null}\n            <Link className="ghostButton" href="/social">Threads 운영</Link>\n            <Link className="ghostButton" href="/tools">콘텐츠 도구</Link>\n          </div>
        </div>
        <form className="workflowForm" action="/growth" method="get">
          <div className="formGrid">
            <label>
              <span>상품</span>
              <select name="product_id" defaultValue={productId ? String(productId) : ""}>
                <option value="">전체 캠페인 보기</option>
                {products.items.map((row) => (
                  <option key={row.id} value={row.id}>#{row.id} · {row.name} · {row.sku}</option>
                ))}
              </select>
            </label>
          </div>
          <button className="ghostButton" type="submit">선택 상품 불러오기</button>
        </form>
      </section>

      {productId ? (
        <section className="panel">
          <div className="panelHead">
            <div>
              <span className="eyebrow">새 캠페인</span>
              <h2>{board.product_link?.name || `상품 #${productId}`}</h2>
              <small className="muted">{board.product_link?.sku || "SKU 연결 확인 중"}</small>
            </div>
          </div>
          <form className="workflowForm" action={createGrowthCampaign}>
            <input type="hidden" name="product_id" value={productId} />
            <div className="formGrid">
              <label><span>판매 연결 채널</span><select name="target_platform"><option value="smartstore">네이버 스마트스토어</option><option value="coupang">쿠팡</option></select></label>
              <label><span>실제 상품 판매 URL</span><input name="destination_url" placeholder="https://..." /></label>
              <label><span>Threads 콘텐츠 각도</span><select name="threads_angle"><option value="problem_solution">문제 해결형</option><option value="experience">경험형</option><option value="question">질문형</option><option value="comparison">비교형</option></select></label>
              <label><span>말투</span><select name="threads_tone"><option value="zalpa">자연체</option><option value="casual">캐주얼</option><option value="clean">담백한 판매형</option></select></label>
            </div>
            <label><span>댓글 CTA 키워드</span><input name="cta_keyword" placeholder="비우면 상품 정보에서 자동 생성" /></label>
            <button className="primaryButton" type="submit">통합 성장 캠페인 생성</button>
          </form>
        </section>
      ) : null}

      <section className="panel accentPanel">
        <span className="eyebrow">연결 구조</span>
        <h2>상품 하나를 중심으로 모든 성장 데이터가 연결됩니다</h2>
        <div className="pipeline">
          <span>통합 상품</span><i>→</i><span>상세페이지 자산</span><i>→</i><span>Threads 초안</span>
          <i>→</i><span>Tracking Link</span><i>→</i><span>예약 게시</span><i>→</i>
          <span>클릭·주문 귀속</span><i>→</i><span>실제 순이익 학습</span><i>→</i><span>다음 캠페인 최적화</span>
        </div>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead">
          <div><span className="eyebrow">캠페인 현황</span><h2>상품 성장 워크플로우</h2></div>
          <span className="muted">{board.workflows.length}개</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>캠페인</th><th>상품</th><th>상태</th><th>상세</th><th>초안</th><th>추적</th><th>게시</th><th>주문</th><th>순이익</th><th>계획</th></tr>
            </thead>
            <tbody>
              {board.workflows.map((row) => (
                <tr key={row.id}>
                  <td><strong>{row.campaign_key}</strong><small className="cellSub">#{row.id} · {row.target_platform || "—"}</small></td>
                  <td>{row.product?.name || `기존 상품 #${row.product_id}`}</td>
                  <td><span className="statePill">{koStatus(row.status)}</span></td>
                  <td>{row.detail?.ready ? "준비" : "미준비"}</td>
                  <td>{row.drafts?.length ?? 0}</td>
                  <td>{row.tracking?.ready ? (row.tracking.public ? "공개 준비" : "내부 연결") : "미준비"}</td>
                  <td>{row.performance?.published_posts ?? 0}</td>
                  <td>{row.performance?.attributed_orders ?? 0}</td>
                  <td>₩{won.format(row.profit?.net_profit ?? 0)}</td>
                  <td>
                    <form action={buildGrowthPlan}>
                      <input type="hidden" name="workflow_id" value={row.id} />
                      <input type="hidden" name="product_id" value={productId || 0} />
                      <button className="ghostButton" type="submit">AI 실행 계획</button>
                    </form>
                  </td>
                </tr>
              ))}
              {!board.workflows.length ? (
                <tr><td colSpan={10} className="muted">연결된 성장 캠페인이 없습니다.</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className="twoCol">
        <article className="panel">
          <span className="eyebrow">수익 인텔리전스</span>
          <h2>실제 귀속 손익</h2>
          <div className="sourceInsightGrid">
            <div><span>귀속 매출</span><strong>₩{won.format(board.profit.total_revenue)}</strong></div>
            <div><span>실제/추정 순이익</span><strong>₩{won.format(board.profit.total_net_profit)}</strong></div>
            <div><span>추적 클릭</span><strong>{won.format(board.profit.total_clicks)}</strong></div>
            <div><span>귀속 주문</span><strong>{won.format(board.profit.total_orders)}</strong></div>
          </div>
        </article>
        <article className="panel">
          <span className="eyebrow">다음 이관 대상</span>
          <h2>8501 콘텐츠 기능의 안전한 이전</h2>
          <p className="muted">AI 콘텐츠 생성·이미지 생성·Threads 예약 발행은 비용/외부 게시가 발생할 수 있으므로 3000에서도 명시 승인 경계를 유지합니다. Threads 현황과 댓글/구매가능고객은 소셜커머스 화면에서 확인합니다.</p>
          <div className="pipeline">
            <span>AI 카피</span><i>→</i><span>이미지 생성</span><i>→</i><span>예약 게시</span><i>→</i><span>수익 학습</span>
          </div>
        </article>
      </section>
    </PageShell>
  );
}
