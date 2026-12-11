import { PageShell } from "@/components/page-shell";
import { commerceGet, type PricingBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

function pct(value: number) {
  return `${(value * 100).toFixed(1)}%`;
}

export default async function PricingPage() {
  const data = await commerceGet<PricingBoard>("/pricing?limit=300");
  const metrics = [
    ["Listing", data.metrics.listings],
    ["목표마진 충족", data.metrics.profitable],
    ["목표마진 미달", data.metrics.below_target],
    ["원가 미확인", data.metrics.cost_unknown],
    ["역마진", data.metrics.negative_margin],
  ];

  return (
    <PageShell
      eyebrow="PRICING INTELLIGENCE"
      title="가격·마진"
      description="Master Product·Listing·Supplier Offer를 연결해 현재 수익성과 권장 판매가를 계산합니다."
    >
      <section className="metricGrid">
        {metrics.map(([label, value]) => (
          <article className="metricCard" key={String(label)}>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>목표 마진 {pct(data.policy.target_margin_rate)}</small>
          </article>
        ))}
      </section>

      <section className="panel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">ESTIMATION NOTICE</span>
            <h2>수수료 추정 정책</h2>
          </div>
        </div>
        <p className="muted">
          현재 v4는 tenant별 카테고리 실제 수수료 테이블 전환 전 단계라 쿠팡 {pct(data.policy.fallback_fee_rate.coupang ?? 0)} ·
          스마트스토어 {pct(data.policy.fallback_fee_rate.smartstore ?? 0)} fallback을 사용합니다.
          따라서 아래 마진은 추정치이며 자동 가격변경 근거로 단독 사용하지 않습니다.
        </p>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>Listing Margin Board</h2>
          <span className="muted">원가·배송비·추정 수수료 반영</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>채널</th><th>SKU / 상품</th><th>판매가</th><th>공급가</th>
                <th>배송비</th><th>추정 수수료</th><th>추정 마진</th><th>권장가</th><th>위험</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.listing_id}>
                  <td>{row.platform}</td>
                  <td>
                    <strong>{row.product_name}</strong>
                    <small className="cellSub mono">{row.sku}</small>
                  </td>
                  <td>₩{won.format(row.sale_price_krw)}</td>
                  <td>{row.supply_price_krw ? `₩${won.format(row.supply_price_krw)}` : "미확인"}</td>
                  <td>₩{won.format(row.supplier_shipping_krw)}</td>
                  <td>{pct(row.estimated_fee_rate)}<small className="cellSub">₩{won.format(row.estimated_fee_krw)}</small></td>
                  <td className={row.estimated_contribution_krw < 0 ? "dangerText" : ""}>
                    {row.supply_price_krw ? pct(row.estimated_margin_rate) : "—"}
                    {row.supply_price_krw ? <small className="cellSub">₩{won.format(row.estimated_contribution_krw)}</small> : null}
                  </td>
                  <td>{row.recommended_price_krw ? `₩${won.format(row.recommended_price_krw)}` : "—"}</td>
                  <td><span className={row.risk === "OK" ? "statePill" : "riskPill"}>{row.risk}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
