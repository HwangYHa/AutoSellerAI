import { PageShell } from "@/components/page-shell";
import { commerceGet, type InventoryBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

export default async function InventoryPage() {
  const data = await commerceGet<InventoryBoard>("/inventory?limit=300");
  const metrics = [
    ["통합 상품", data.metrics.products],
    ["재고 확인", data.metrics.known_stock],
    ["재고 미확인", data.metrics.unknown_stock],
    ["저재고", data.metrics.low_stock],
    ["품절", data.metrics.sold_out],
    ["자동 품절", data.metrics.auto_sold_out],
  ];

  return (
    <PageShell
      eyebrow="INVENTORY CONTROL"
      title="재고"
      description="공급처 Offer, 안전재고 정책, 자동품절 상태와 채널 Listing을 Master Product 기준으로 관리합니다."
    >
      <section className="metricGrid">
        {metrics.map(([label, value]) => (
          <article className="metricCard" key={String(label)}>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>공급처 freshness {data.freshness_hours}시간 기준</small>
          </article>
        ))}
      </section>

      <section className="panel tablePanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">MASTER SKU INVENTORY</span>
            <h2>통합 재고 원장</h2>
          </div>
          <span className="muted">STALE {data.metrics.stale}건</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>SKU / 상품</th><th>관측재고</th><th>판매가능</th><th>안전/예약</th>
                <th>공급가</th><th>채널 Listing</th><th>자동화</th><th>위험</th><th>최근 동기화</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.product_id}>
                  <td>
                    <strong>{row.product_name}</strong>
                    <small className="cellSub mono">{row.sku}</small>
                  </td>
                  <td>{row.observed_stock === null ? "미확인" : won.format(row.observed_stock)}</td>
                  <td>{row.sellable_stock === null ? "—" : won.format(row.sellable_stock)}</td>
                  <td>{row.safety_stock} / {row.reserved_qty}</td>
                  <td>{row.best_supply_price_krw ? `₩${won.format(row.best_supply_price_krw)}` : "—"}</td>
                  <td>
                    {row.active_listing_count} active
                    <small className="cellSub">{row.paused_listing_count} paused</small>
                  </td>
                  <td>
                    {row.auto_soldout_enabled ? "ON" : "OFF"}
                    <small className="cellSub">
                      {row.auto_sold_out ? "자동 품절 적용중" : row.last_action || "대기"}
                    </small>
                  </td>
                  <td><span className={row.risk === "OK" ? "statePill" : "riskPill"}>{row.risk}</span></td>
                  <td className="mono">
                    {row.offer_last_synced_at ? new Date(row.offer_last_synced_at).toLocaleString("ko-KR") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
