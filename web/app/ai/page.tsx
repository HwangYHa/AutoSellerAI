import { PageShell } from "@/components/page-shell";
import { commerceGet, type AIOperationsBoard } from "@/lib/api";
import { AgentPanel } from "./agent-panel";
import { koAction, koRisk, koStatus } from "@/lib/ko-labels";

export default async function AIOperationsPage() {
  const data = await commerceGet<AIOperationsBoard>("/ai/operations");
  return (
    <PageShell
      eyebrow="AI 운영"
      title="AI 운영 에이전트"
      description="AI는 운영 상태를 분석하고 작업 제안을 제안하며, 위험한 외부 변경은 승인/Outbox 계층이 실행합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>긴급</span><strong>{data.metrics.critical}</strong><small>즉시 검토</small></article>
        <article className="metricCard"><span>경고</span><strong>{data.metrics.warnings}</strong><small>운영 위험</small></article>
        <article className="metricCard"><span>작업 제안</span><strong>{data.metrics.proposals}</strong><small>AI / Workflow</small></article>
        <article className="metricCard"><span>승인 대기</span><strong>{data.metrics.pending_approvals}</strong><small>사람 검토 필요</small></article>
        <article className="metricCard"><span>실패 작업</span><strong>{data.metrics.failed_tasks}</strong><small>운영 관제</small></article>
      </section>

      <AgentPanel />

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">AI 제공자</span><h2>AI 제공자 상태</h2></div>
        </div>
        <div className="costGrid">
          <div><span>Claude</span><strong>{data.providers.claude_configured ? "설정됨" : "미설정"}</strong></div>
          <div><span>OpenAI</span><strong>{data.providers.openai_configured ? "설정됨" : "미설정"}</strong></div>
          <div><span>이미지 AI</span><strong>{data.providers.image_ai_enabled ? "활성" : "비활성"}</strong></div>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>운영 인사이트</h2><span className="muted">재고·가격·실손익·Queue 종합</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>심각도</th><th>코드</th><th>인사이트</th><th>설명</th><th>건수</th></tr></thead>
            <tbody>
              {data.insights.map((row) => (
                <tr key={row.code}>
                  <td><span className={row.severity === "ok" || row.severity === "info" ? "statePill" : "riskPill"}>{koStatus(row.severity)}</span></td>
                  <td className="mono">{row.code}</td>
                  <td><strong>{row.title}</strong></td>
                  <td>{row.detail}</td>
                  <td>{row.count || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>작업 제안</h2><span className="muted">실행 전 승인 가능한 제안</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>출처</th><th>제안</th><th>작업</th><th>위험도</th><th>상태</th><th>생성</th></tr></thead>
            <tbody>
              {data.proposals.map((row) => (
                <tr key={row.id}>
                  <td>{row.source}</td>
                  <td><strong>{row.title}</strong><small className="cellSub">{row.summary || "—"}</small></td>
                  <td>{row.action_type ? <><strong>{koAction(row.action_type)}</strong><small className="cellSub mono">{row.action_type}</small></> : "—"}</td>
                  <td><span className={row.risk_level === "low" ? "statePill" : "riskPill"}>{koRisk(row.risk_level)}</span></td>
                  <td>{koStatus(row.status)}</td>
                  <td className="mono">{new Date(row.created_at).toLocaleString("ko-KR")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
