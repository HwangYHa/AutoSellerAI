import { PageShell } from "@/components/page-shell";
import { commerceGet, type SettlementBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");
const pct = (value: number) => `${(value * 100).toFixed(1)}%`;

export default async function SettlementPage() {
  const data = await commerceGet<SettlementBoard>("/settlement?limit=300");
  const m = data.metrics;

  return (
    <PageShell
      eyebrow="FINANCE · PROFIT LEDGER"
      title="정산·실순이익"
      description="판매채널 정산과 실제 공급비용을 연결해 매출이 아니라 최종 순이익을 기준으로 운영합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>매출</span><strong>₩{won.format(m.gross_revenue_krw)}</strong><small>{m.lines}개 원장</small></article>
        <article className="metricCard"><span>총비용</span><strong>₩{won.format(m.total_cost_krw)}</strong><small>공급가·수수료·배송·광고·반품·세금</small></article>
        <article className="metricCard"><span>순이익</span><strong>₩{won.format(m.net_profit_krw)}</strong><small>실마진 {pct(m.margin_rate)}</small></article>
        <article className="metricCard"><span>정산 완료</span><strong>{m.settled_lines}</strong><small>settled</small></article>
        <article className="metricCard"><span>잠정 원장</span><strong>{m.provisional_lines}</strong><small>estimated / provisional / adjusted</small></article>
      </section>

      <section className="panel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">COST BREAKDOWN</span>
            <h2>비용 구성</h2>
          </div>
        </div>
        <div className="costGrid">
          <div><span>공급가</span><strong>₩{won.format(m.supply_cost_krw)}</strong></div>
          <div><span>플랫폼 수수료</span><strong>₩{won.format(m.platform_fee_krw)}</strong></div>
          <div><span>배송비</span><strong>₩{won.format(m.shipping_cost_krw)}</strong></div>
          <div><span>광고비</span><strong>₩{won.format(m.ad_cost_krw)}</strong></div>
          <div><span>반품비</span><strong>₩{won.format(m.return_cost_krw)}</strong></div>
          <div><span>세금비용</span><strong>₩{won.format(m.tax_cost_krw)}</strong></div>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>Order Item P&amp;L Ledger</h2>
          <span className="muted">실제 비용 스냅샷 기준</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>채널</th><th>주문번호</th><th>상품</th><th>매출</th><th>공급가</th>
                <th>수수료</th><th>배송</th><th>광고/반품/세금</th><th>순이익</th><th>마진</th><th>상태</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.settlement_line_id}>
                  <td>{row.platform}</td>
                  <td className="mono">{row.external_order_id}</td>
                  <td><strong>{row.product_name || "상품명 미확인"}</strong><small className="cellSub">수량 {row.quantity}</small></td>
                  <td>₩{won.format(row.gross_revenue_krw)}</td>
                  <td>₩{won.format(row.supply_cost_krw)}</td>
                  <td>₩{won.format(row.platform_fee_krw)}</td>
                  <td>₩{won.format(row.shipping_cost_krw)}</td>
                  <td>
                    ₩{won.format(row.ad_cost_krw + row.return_cost_krw + row.tax_cost_krw)}
                    <small className="cellSub">광고 {won.format(row.ad_cost_krw)} · 반품 {won.format(row.return_cost_krw)} · 세금 {won.format(row.tax_cost_krw)}</small>
                  </td>
                  <td className={row.net_profit_krw < 0 ? "dangerText" : ""}>₩{won.format(row.net_profit_krw)}</td>
                  <td>{pct(row.margin_rate)}</td>
                  <td><span className={row.status === "settled" ? "statePill" : "riskPill"}>{row.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
