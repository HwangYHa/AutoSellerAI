import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type Collection,
  type ProductDetail,
  type ProductRow,
} from "@/lib/api";
import { ProductWorkspace } from "./product-workspace";
import { koStatus } from "@/lib/ko-labels";

const won = new Intl.NumberFormat("ko-KR");

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function productUrl(query: {
  keyword: string;
  status: string;
  channel: string;
  offset: number;
  limit: number;
}) {
  const params = new URLSearchParams();
  if (query.keyword) params.set("keyword", query.keyword);
  if (query.status) params.set("status", query.status);
  if (query.channel) params.set("channel", query.channel);
  if (query.offset > 0) params.set("offset", String(query.offset));
  if (query.limit !== 100) params.set("limit", String(query.limit));
  const value = params.toString();
  return value ? `/products?${value}` : "/products";
}

export default async function ProductsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const selected = Math.max(0, numberParam(params.selected, 0));
  const query = {
    keyword: textParam(params.keyword),
    status: textParam(params.status),
    channel: textParam(params.channel).toLowerCase(),
    offset: Math.max(0, numberParam(params.offset, 0)),
    limit: Math.max(25, Math.min(200, numberParam(params.limit, 100))),
  };
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const apiParams = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.keyword) apiParams.set("keyword", query.keyword);
  if (query.status) apiParams.set("status", query.status);
  if (query.channel) apiParams.set("channel", query.channel);

  const data = await commerceGet<Collection<ProductRow>>(
    `/products?${apiParams.toString()}`,
  );
  const detail = selected
    ? await commerceGet<ProductDetail>(`/products/${selected}`)
    : null;
  const closeHref = productUrl(query);

  return (
    <PageShell
      eyebrow="상품 정보 관리 · 상품 운영"
      title="상품센터"
      description="통합 상품 기준으로 공급처·원가·재고·판매채널을 검색하고 대량 작업을 승인 흐름으로 처리합니다."
    >
      <ProductWorkspace
        items={data.items}
        query={query}
        notice={notice}
        error={error}
      />

      {detail ? (
        <>
          <Link href={closeHref} className="drawerBackdrop" aria-label="상품 상세 닫기" />
          <aside className="detailDrawer">
            <div className="drawerHead">
              <div>
                <span className="eyebrow">상품 상세</span>
                <h2>{detail.product.name}</h2>
                <small className="mono">{detail.product.sku}</small>
              </div>
              <Link href={closeHref} className="drawerClose" aria-label="닫기">×</Link>
            </div>

            <div className="detailFacts">
              <div><span>상태</span><strong>{koStatus(detail.product.status)}</strong></div>
              <div><span>유형</span><strong>{detail.product.product_type}</strong></div>
              <div><span>브랜드</span><strong>{detail.product.brand || "—"}</strong></div>
              <div><span>카테고리</span><strong>{detail.product.category || "—"}</strong></div>
              <div><span>원산지</span><strong>{detail.product.origin || "—"}</strong></div>
              <div><span>소재</span><strong>{detail.product.material || "—"}</strong></div>
            </div>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>연결된 운영 화면</h3><span>상품 #{detail.product.id}</span>
              </div>
              <div className="linkedWorkspaceGrid">
                <Link className="ghostButton" href={`/products/mapping/${detail.product.id}`}>공급처 매핑</Link>
                <Link className="ghostButton" href={`/pricing?keyword=${encodeURIComponent(detail.product.sku)}`}>가격·마진</Link>
                <Link className="ghostButton" href={`/inventory?keyword=${encodeURIComponent(detail.product.sku)}`}>재고</Link>
                <Link className="ghostButton" href={`/seo?product_id=${detail.product.id}`}>SEO 진단</Link>
                <Link className="ghostButton" href={`/sourcing?keyword=${encodeURIComponent(detail.product.name)}`}>유사상품 소싱</Link>
                <Link className="ghostButton" href={`/growth?product_id=${detail.product.id}`}>성장 허브</Link>
                <Link className="ghostButton" href="/automation">워크플로우</Link>
                <Link className="ghostButton" href="/ai">AI 운영 에이전트</Link>
              </div>
              <small className="muted">같은 상품 ID와 SKU를 기준으로 관련 화면을 이어서 확인합니다.</small>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>공급처 오퍼</h3><span>{detail.offers.length}</span>
              </div>
              <div className="drawerList">
                {detail.offers.length ? detail.offers.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.supplier_name}</strong>
                      <small className="mono">{row.supplier_product_id}</small>
                    </div>
                    <div className="drawerValue">
                      <strong>₩{won.format(row.supply_price_krw)}</strong>
                      <small>배송 ₩{won.format(row.shipping_fee_krw)} · 재고 {row.stock_qty ?? "?"}</small>
                    </div>
                  </article>
                )) : <p className="muted">연결된 공급처 오퍼가 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>판매채널 등록</h3><span>{detail.listings.length}</span>
              </div>
              <div className="drawerList">
                {detail.listings.length ? detail.listings.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.platform}</strong>
                      <small className="mono">{row.external_product_id || "미발행"}</small>
                    </div>
                    <div className="drawerValue">
                      <strong>₩{won.format(row.sale_price_krw)}</strong>
                      <small>{koStatus(row.status)}{row.error ? ` · ${row.error}` : ""}</small>
                    </div>
                  </article>
                )) : <p className="muted">판매채널 등록 정보가 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>옵션</h3><span>{detail.variants.length}</span>
              </div>
              <div className="drawerList compact">
                {detail.variants.length ? detail.variants.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.option_key || "기본 옵션"}</strong>
                      <small className="mono">{row.sku}</small>
                    </div>
                    <span className="statePill">{koStatus(row.status)}</span>
                  </article>
                )) : <p className="muted">옵션이 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>상태 변경 이력</h3><span>{detail.transitions.length}</span>
              </div>
              <div className="timelineList">
                {detail.transitions.length ? detail.transitions.map((row) => (
                  <div key={row.id}>
                    <span className="timelineDot" />
                    <div>
                      <strong>{koStatus(row.from_state)} → {koStatus(row.to_state)}</strong>
                      <small>{row.reason || "상태 변경"} · {row.actor}</small>
                    </div>
                  </div>
                )) : <p className="muted">상태이력이 없습니다.</p>}
              </div>
            </section>
          </aside>
        </>
      ) : null}
    </PageShell>
  );
}
