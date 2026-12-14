import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type Collection,
  type ProductDetail,
  type ProductRow,
} from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

function selectedId(value: string | string[] | undefined) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? 0);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

export default async function ProductsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const selected = selectedId(params.selected);
  const data = await commerceGet<Collection<ProductRow>>("/products?limit=200");
  const detail = selected
    ? await commerceGet<ProductDetail>(`/products/${selected}`)
    : null;

  return (
    <PageShell
      eyebrow="PIM · PRODUCT MASTER"
      title="통합 상품"
      description="공급상품과 판매채널 Listing을 하나의 Master Product 기준으로 관리합니다."
    >
      <section className="panel tablePanel">
        <div className="panelHead">
          <h2>{data.count}개 상품</h2>
          <span className="muted">행을 눌러 상세 Drawer 열기</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>SKU</th><th>상품명</th><th>카테고리</th><th>채널</th><th>상태</th><th>Listing</th></tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.id} className={selected === row.id ? "selectedRow" : ""}>
                  <td className="mono">
                    <Link className="rowLink" href={`/products?selected=${row.id}`}>
                      {row.sku}
                    </Link>
                  </td>
                  <td>
                    <Link className="rowLink" href={`/products?selected=${row.id}`}>
                      <strong>{row.name}</strong>
                      <small className="cellSub">{row.brand || "브랜드 미지정"}</small>
                    </Link>
                  </td>
                  <td>{row.category || "—"}</td>
                  <td>{row.channels.length ? row.channels.join(" · ") : "미등록"}</td>
                  <td><span className="statePill">{row.status}</span></td>
                  <td>{row.listing_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {detail ? (
        <>
          <Link href="/products" className="drawerBackdrop" aria-label="상품 상세 닫기" />
          <aside className="detailDrawer">
            <div className="drawerHead">
              <div>
                <span className="eyebrow">PRODUCT DETAIL</span>
                <h2>{detail.product.name}</h2>
                <small className="mono">{detail.product.sku}</small>
              </div>
              <Link href="/products" className="drawerClose" aria-label="닫기">×</Link>
            </div>

            <div className="detailFacts">
              <div><span>상태</span><strong>{detail.product.status}</strong></div>
              <div><span>유형</span><strong>{detail.product.product_type}</strong></div>
              <div><span>브랜드</span><strong>{detail.product.brand || "—"}</strong></div>
              <div><span>카테고리</span><strong>{detail.product.category || "—"}</strong></div>
              <div><span>원산지</span><strong>{detail.product.origin || "—"}</strong></div>
              <div><span>소재</span><strong>{detail.product.material || "—"}</strong></div>
            </div>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>Supplier Offers</h3><span>{detail.offers.length}</span>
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
                )) : <p className="muted">연결된 공급 Offer가 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>Listings</h3><span>{detail.listings.length}</span>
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
                      <small>{row.status}{row.error ? ` · ${row.error}` : ""}</small>
                    </div>
                  </article>
                )) : <p className="muted">판매채널 Listing이 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>Variants</h3><span>{detail.variants.length}</span>
              </div>
              <div className="drawerList compact">
                {detail.variants.length ? detail.variants.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.option_key || "기본 옵션"}</strong>
                      <small className="mono">{row.sku}</small>
                    </div>
                    <span className="statePill">{row.status}</span>
                  </article>
                )) : <p className="muted">Variant가 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead">
                <h3>State History</h3><span>{detail.transitions.length}</span>
              </div>
              <div className="timelineList">
                {detail.transitions.length ? detail.transitions.map((row) => (
                  <div key={row.id}>
                    <span className="timelineDot" />
                    <div>
                      <strong>{row.from_state} → {row.to_state}</strong>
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
