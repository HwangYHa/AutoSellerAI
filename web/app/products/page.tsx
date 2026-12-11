import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type ProductRow } from "@/lib/api";

export default async function ProductsPage() {
  const data = await commerceGet<Collection<ProductRow>>("/products?limit=200");
  return (
    <PageShell
      eyebrow="PIM · PRODUCT MASTER"
      title="통합 상품"
      description="공급상품과 판매채널 Listing을 하나의 Master Product 기준으로 관리합니다."
    >
      <section className="panel tablePanel">
        <div className="panelHead">
          <h2>{data.count}개 상품</h2>
          <span className="muted">Master SKU 기준</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>SKU</th><th>상품명</th><th>카테고리</th><th>채널</th><th>상태</th><th>Listing</th></tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.id}>
                  <td className="mono">{row.sku}</td>
                  <td><strong>{row.name}</strong><small className="cellSub">{row.brand || "브랜드 미지정"}</small></td>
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
    </PageShell>
  );
}
