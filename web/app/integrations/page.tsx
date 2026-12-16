import { PageShell } from "@/components/page-shell";
import { commerceGet, type IntegrationBoard, type SourcingProviderStatus } from "@/lib/api";
import { koCapability, koStatus } from "@/lib/ko-labels";

export default async function IntegrationsPage() {
  const [data, sourcing] = await Promise.all([\n    commerceGet<IntegrationBoard>("/integrations"),\n    commerceGet<SourcingProviderStatus>("/sourcing/status"),\n  ]);
  return (
    <PageShell
      eyebrow="연동 허브"
      title="연동"
      description="판매채널과 공급처 계정을 표준 어댑터로 연결하고, 자격증명 원문을 노출하지 않은 채 연동 상태를 관리합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>판매채널</span><strong>{data.metrics.marketplaces_configured}/{data.metrics.marketplaces}</strong><small>설정 완료</small></article>
        <article className="metricCard"><span>공급처</span><strong>{data.metrics.suppliers_configured}/{data.metrics.suppliers}</strong><small>설정 완료</small></article>
      </section>

      <section className="panel" style={{marginBottom: 18}}>\n        <div className="panelHead"><div><span className="eyebrow">수요 데이터 연동</span><h2>상품 소싱 외부 지표</h2></div></div>\n        <div className="sourceInsightGrid">\n          <div><span>네이버 데이터랩</span><strong>{sourcing.naver_datalab.configured ? "사용 가능" : "설정 필요"}</strong><small>{sourcing.naver_datalab.metric}</small></div>\n          <div><span>검색광고 키워드 도구</span><strong>{sourcing.naver_searchads.configured ? "사용 가능" : "설정 필요"}</strong><small>{sourcing.naver_searchads.metric}</small></div>\n          <div><span>연결 공급처</span><strong>{sourcing.suppliers_configured}/{sourcing.suppliers.length}</strong><small>통합 소싱 검색</small></div>\n          <div><span>활용 화면</span><strong>상품 소싱</strong><small>검색량·추세·경쟁도·공급가 결합</small></div>\n        </div>\n      </section>\n\n      <section className="panel tablePanel">
        <div className="panelHead"><h2>판매채널 어댑터</h2><span className="muted">상품·주문·가격·재고·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>채널</th><th>계정</th><th>연동 상태</th><th>설정</th><th>지원 기능</th><th>연결 방식</th></tr></thead>
            <tbody>
              {data.marketplaces.map((row) => (
                <tr key={`${row.platform}:${row.account_key}`}>
                  <td><strong>{row.platform}</strong></td>
                  <td>{row.display_name || row.account_key}<small className="cellSub mono">{row.account_key}</small></td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{koStatus(row.status)}</span></td>
                  <td>{row.configured ? "자격증명 확인됨" : "설정 필요"}</td>
                  <td>{row.capabilities.map(koCapability).join(" · ") || "—"}</td>
                  <td>{row.source === "runtime" ? "런타임" : row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>공급처 어댑터</h2><span className="muted">검색·원가·재고·발주·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>공급처</th><th>계정</th><th>연동 상태</th><th>연결 상태</th><th>지원 기능</th><th>연결 방식</th></tr></thead>
            <tbody>
              {data.suppliers.map((row) => (
                <tr key={`${row.code}:${row.account_key}`}>
                  <td><strong>{row.name}</strong><small className="cellSub mono">{row.code}</small></td>
                  <td>{row.account_key}</td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.configured ? "설정됨" : "미설정"}</span></td>
                  <td>{row.connection_status ? koStatus(row.connection_status) : "연결 정보 없음"}</td>
                  <td>{row.capabilities.map(koCapability).join(" · ") || "—"}</td>
                  <td>{row.source === "runtime" ? "런타임" : row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
