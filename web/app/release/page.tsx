import { PageShell } from "@/components/page-shell";
import { commerceGet, type ReleaseReadiness } from "@/lib/api";

export default async function ReleasePage() {
  const report = await commerceGet<ReleaseReadiness>("/operations/release-readiness?strict=true");

  return (
    <PageShell
      eyebrow="PRODUCTION READINESS"
      title="출시 준비"
      description="상용 배포 전 인프라·보안·연동·복구·관측성 조건을 자동 점검합니다."
    >
      <section className="panel releaseHero">
        <div>
          <span className="eyebrow">PROMOTION GATE</span>
          <h2>
            <span className={report.ready_for_production ? "statePill" : "riskPill"}>
              {report.ready_for_production ? "READY" : "BLOCKED"}
            </span>
            <span>{report.environment}</span>
          </h2>
          <p className="muted">
            Blocker가 1건이라도 있으면 production 승격을 진행하지 않습니다.
          </p>
        </div>
        <strong className="roadmapPercent">
          {report.summary.passed}/{report.summary.total}
        </strong>
      </section>

      <section className="metricGrid" style={{marginTop: 18}}>
        <article className="metricCard"><span>통과</span><strong>{report.summary.passed}</strong><small>production-safe</small></article>
        <article className="metricCard"><span>경고</span><strong>{report.summary.warnings}</strong><small>권장 개선</small></article>
        <article className="metricCard"><span>Blocker</span><strong>{report.summary.blockers}</strong><small>배포 차단</small></article>
        <article className="metricCard"><span>Tenant</span><strong>{report.tenant_id}</strong><small>tenant scoped</small></article>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>Production Checklist</h2>
          <span className="muted">읽기 전용 자동 점검</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>상태</th><th>검사</th><th>현재값</th><th>배포차단</th><th>조치</th></tr></thead>
            <tbody>
              {report.checks.map((row) => (
                <tr key={row.key}>
                  <td>
                    <span className={row.status === "pass" ? "statePill" : "riskPill"}>
                      {row.status.toUpperCase()}
                    </span>
                  </td>
                  <td><strong>{row.label}</strong><small className="cellSub mono">{row.key}</small></td>
                  <td>{row.detail}</td>
                  <td>{row.blocking && row.status === "fail" ? <span className="riskPill">BLOCKER</span> : "—"}</td>
                  <td>{row.status === "pass" ? "—" : row.remediation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">CLI GATE</span><h2>배포 전 명령</h2></div>
        </div>
        <pre className="commandBox">python scripts/production_readiness.py --strict --json</pre>
        <div style={{height: 10}} />
        <pre className="commandBox">python scripts/marketplace_credential_readonly_e2e.py --platform all --confirm-live-readonly</pre>
      </section>
    </PageShell>
  );
}
