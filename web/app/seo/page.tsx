import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type ProductRow, type SeoBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { runSeoAudit, syncSeoCatalog } from "./actions";

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export default async function SeoPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const productId = Math.max(0, numberParam(params.product_id, 0));
  const platform = textParam(params.platform).toLowerCase();
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const products = await commerceGet<Collection<ProductRow>>("/products?limit=200");
  const query = new URLSearchParams({ limit: "500" });
  if (productId) query.set("product_id", String(productId));
  if (platform) query.set("platform", platform);
  const board = await commerceGet<SeoBoard>(`/seo?${query.toString()}`);

  return (
    <PageShell
      eyebrow="마켓 SEO · 상품정보 진단"
      title="SEO 최적화 센터"
      description="쿠팡·스마트스토어의 실제 상품정보를 읽어 상품명·태그·상세정보·카테고리 메타와 판매 신호를 진단합니다. 라이브 상품은 이 화면에서 직접 변경하지 않습니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="metricGrid">
        <article className="metricCard"><span>최근 진단</span><strong>{board.metrics.audits}</strong><small>현재 필터 기준</small></article>
        <article className="metricCard"><span>S급 우선 검토</span><strong>{board.metrics.grade_s}</strong><small>기회점수 상위</small></article>
        <article className="metricCard"><span>A급</span><strong>{board.metrics.grade_a}</strong><small>개선 후보</small></article>
        <article className="metricCard"><span>치명 문제</span><strong>{board.metrics.critical}</strong><small>필수 정보/API 오류 포함</small></article>
        <article className="metricCard"><span>판매이력 보호</span><strong>{board.metrics.sales_protected}</strong><small>제목 변경 주의</small></article>
      </section>

      <section className="panel accentPanel">
        <div className="panelHead">
          <div><span className="eyebrow">안전 원칙</span><h2>읽기·진단은 자동, 실제 수정은 승인 경계 유지</h2></div>
          <Link className="ghostButton" href="/approvals">승인 작업함</Link>
        </div>
        <p>카테고리·가격·배송·대표이미지·확인되지 않은 속성은 자동 변경하지 않습니다. 현재 3000 화면에서는 진단 결과와 권장안을 연결하고, 외부 변경은 기존 승인/아웃박스/워커 경계를 따릅니다.</p>
      </section>

      <section className="twoCol">
        <article className="panel">
          <span className="eyebrow">판매채널 역동기화</span>
          <h2>쿠팡·스마트스토어 상품 다시 읽기</h2>
          <p className="muted">판매채널 상품을 로컬 원장으로 다시 읽어오는 안전 작업입니다. 외부 상품은 수정하지 않습니다.</p>
          <form action={syncSeoCatalog} className="seoActionForm">
            <label><input type="checkbox" name="platforms" value="coupang" defaultChecked /> 쿠팡</label>
            <label><input type="checkbox" name="platforms" value="smartstore" defaultChecked /> 스마트스토어</label>
            <button className="primaryButton" type="submit">읽기 전용 동기화 등록</button>
          </form>
        </article>

        <article className="panel">
          <span className="eyebrow">상품 선택 진단</span>
          <h2>통합 상품과 SEO 진단 연결</h2>
          <form action={runSeoAudit} className="seoActionForm">
            <select name="selected_product" defaultValue={productId ? String(productId) : ""}>
              <option value="">전체 최신 진단 보기</option>
              {products.items.map((row) => <option key={row.id} value={row.id}>#{row.id} · {row.name} · {row.sku}</option>)}
            </select>
            {productId ? <input type="hidden" name="product_ids" value={productId} /> : null}
            <label><input type="checkbox" name="platforms" value="coupang" defaultChecked={platform !== "smartstore"} /> 쿠팡</label>
            <label><input type="checkbox" name="platforms" value="smartstore" defaultChecked={platform !== "coupang"} /> 스마트스토어</label>
            <label><input type="checkbox" name="deep" value="1" defaultChecked /> 정밀 진단</label>
            <button className="primaryButton" type="submit" disabled={!productId}>선택 상품 진단 등록</button>
          </form>
          {!productId ? <small className="muted">상품을 선택한 뒤 진단을 등록하세요. 대량 전체 진단은 워커 부하를 피하기 위해 선택 상품부터 운영합니다.</small> : null}
        </article>
      </section>

      <section className="panel seoCapabilityPanel">
        <div className="panelHead"><div><span className="eyebrow">플랫폼별 범위</span><h2>확인 가능한 것과 잠금 항목</h2></div></div>
        <div className="seoCapabilityGrid">
          {(["coupang", "smartstore"] as const).map((key) => {
            const item = board.capabilities[key];
            return <article key={key}>
              <strong>{key === "coupang" ? "쿠팡" : "스마트스토어"}</strong>
              <small>조회</small><p>{item.read.join(" · ")}</p>
              <small>승인 후 수정 가능</small><p>{item.write.join(" · ")}</p>
              <small>자동변경 금지</small><p className="dangerText">{item.locked.join(" · ")}</p>
            </article>;
          })}
        </div>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead">
          <div><span className="eyebrow">최근 SEO 진단</span><h2>상품별 개선 우선순위</h2></div>
          <span className="muted">{board.items.length}건</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>등급</th><th>채널 / 상품</th><th>현재점수</th><th>예상점수</th><th>기회점수</th><th>분류</th><th>문제</th><th>판매보호</th><th>연결 화면</th></tr></thead>
            <tbody>
              {board.items.map((row) => (
                <tr key={`${row.platform}:${row.listing_id}`}>
                  <td><span className={row.priority_grade === "S" ? "riskPill" : "statePill"}>{row.priority_grade}</span></td>
                  <td><strong>{row.product_name}</strong><small className="cellSub">{row.platform === "coupang" ? "쿠팡" : "스마트스토어"} · {row.platform_product_id}</small><small className="cellSub mono">{row.sku || `legacy #${row.legacy_product_id}`}</small></td>
                  <td>{row.quality_score.toFixed(1)}</td>
                  <td>{row.proposed_score.toFixed(1)}</td>
                  <td><strong>{row.opportunity_score.toFixed(1)}</strong></td>
                  <td>{row.classification_label}</td>
                  <td><span className={row.critical_count ? "riskPill" : "statePill"}>치명 {row.critical_count} · 경고 {row.warning_count}</span>{row.error ? <small className="cellSub dangerText">{row.error}</small> : null}</td>
                  <td>{row.sales_protected ? "보호 필요" : "—"}</td>
                  <td>
                    <div className="rowActionLinks">
                      {row.os_product_id ? <Link href={`/products?selected=${row.os_product_id}`}>상품</Link> : null}
                      {row.os_product_id ? <Link href={`/pricing?keyword=${encodeURIComponent(row.sku)}`}>가격</Link> : null}
                      {row.os_product_id ? <Link href={`/inventory?keyword=${encodeURIComponent(row.sku)}`}>재고</Link> : null}
                      {row.os_product_id ? <Link href={`/growth?product_id=${row.os_product_id}`}>성장</Link> : null}
                    </div>
                    <small className="cellSub">{koStatus(row.status)}</small>
                  </td>
                </tr>
              ))}
              {!board.items.length ? <tr><td colSpan={9} className="emptyCell">아직 SEO 진단 결과가 없습니다. 상품을 선택해 진단 작업을 등록하세요.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}