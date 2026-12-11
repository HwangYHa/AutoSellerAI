import { PageShell } from "@/components/page-shell";
import { commerceGet, type IntegrationBoard } from "@/lib/api";

export default async function IntegrationsPage() {
  const data = await commerceGet<IntegrationBoard>("/integrations");
  return (
    <PageShell
      eyebrow="INTEGRATION HUB"
      title="연동"
      description="Marketplace와 Supplier 계정을 표준 Adapter 뒤에 격리하고, 자격증명 원문을 노출하지 않은 채 연결 상태를 관리합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>판매채널</span><strong>{data.metrics.marketplaces_configured}/{data.metrics.marketplaces}</strong><small>configured</small></article>
        <article className="metricCard"><span>공급처</span><strong>{data.metrics.suppliers_configured}/{data.metrics.suppliers}</strong><small>configured</small></article>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead"><h2>Marketplace Adapters</h2><span className="muted">상품·주문·가격·재고·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>채널</th><th>계정</th><th>상태</th><th>설정</th><th>Capabilities</th><th>Source</th></tr></thead>
            <tbody>
              {data.marketplaces.map((row) => (
                <tr key={`${row.platform}:${row.account_key}`}>
                  <td><strong>{row.platform}</strong></td>
                  <td>{row.display_name || row.account_key}<small className="cellSub mono">{row.account_key}</small></td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.status}</span></td>
                  <td>{row.configured ? "자격증명 확인됨" : "설정 필요"}</td>
                  <td>{row.capabilities.join(" · ") || "—"}</td>
                  <td>{row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>Supplier Adapters</h2><span className="muted">검색·원가·재고·발주·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>공급처</th><th>계정</th><th>설정</th><th>Connection</th><th>Capabilities</th><th>Source</th></tr></thead>
            <tbody>
              {data.suppliers.map((row) => (
                <tr key={`${row.code}:${row.account_key}`}>
                  <td><strong>{row.name}</strong><small className="cellSub mono">{row.code}</small></td>
                  <td>{row.account_key}</td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.configured ? "configured" : "not_configured"}</span></td>
                  <td>{row.connection_status || "unknown"}</td>
                  <td>{row.capabilities.join(" · ") || "—"}</td>
                  <td>{row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
