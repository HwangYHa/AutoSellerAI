import { PageShell } from "@/components/page-shell";
import { commerceGet, type AutomationBoard } from "@/lib/api";
import { createWorkflowRule, setWorkflowEnabled } from "./actions";

export default async function AutomationPage() {
  const data = await commerceGet<AutomationBoard>("/automation");

  return (
    <PageShell
      eyebrow="AUTOMATION · WHEN / IF / THEN"
      title="자동화 Workflow"
      description="안전 작업은 자동 실행하고, 외부 가격·재고·발주·상품 변경은 승인 가능한 Action Proposal로 분리합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>Workflow</span><strong>{data.metrics.workflow_rules}</strong><small>{data.metrics.enabled_rules} enabled</small></article>
        <article className="metricCard"><span>Scheduler</span><strong>{data.metrics.scheduler_rules}</strong><small>{data.metrics.enabled_schedulers} enabled</small></article>
        <article className="metricCard"><span>Action Proposal</span><strong>{data.metrics.action_proposals}</strong><small>AI/Workflow 제안</small></article>
        <article className="metricCard"><span>승인 대기</span><strong>{data.metrics.pending_approvals}</strong><small>외부 변경 전 검토</small></article>
        <article className="metricCard"><span>Workflow Runs</span><strong>{data.metrics.workflow_runs}</strong><small>실패 {data.metrics.failed_runs} · 부분 {data.metrics.partial_runs}</small></article>
      </section>

      <section className="panel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">RULE BUILDER</span>
            <h2>새 Workflow</h2>
          </div>
          <span className="muted">JSON 조건/액션 계약 · 외부 변경 우회 금지</span>
        </div>
        <form action={createWorkflowRule} className="workflowForm">
          <div className="formGrid">
            <label>이름<input name="name" required placeholder="공급가 상승 마진 경보" /></label>
            <label>WHEN · Trigger<input name="trigger_type" required placeholder="supplier.cost.changed" /></label>
            <label>Risk Mode
              <select name="risk_mode" defaultValue="approval">
                <option value="suggest">suggest</option>
                <option value="approval">approval</option>
                <option value="auto_safe">auto_safe</option>
              </select>
            </label>
            <label>Priority<input name="priority" type="number" defaultValue="100" min="0" max="10000" /></label>
          </div>
          <label>설명<input name="description" placeholder="공급가가 오르고 마진이 기준 이하이면 가격 변경 제안을 생성" /></label>
          <label>IF · Conditions JSON
            <textarea name="conditions" rows={4} defaultValue={'[{"field":"margin_rate","op":"lt","value":0.1}]'} />
          </label>
          <label>THEN · Actions JSON
            <textarea name="actions" rows={4} defaultValue={'[{"type":"proposal","action_type":"marketplace.price.update","title":"가격 변경 검토","risk_level":"high","payload":{}}]'} />
          </label>
          <button className="primaryButton" type="submit">Workflow 저장</button>
        </form>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>Event Workflows</h2><span className="muted">tenant scoped</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>규칙</th><th>WHEN</th><th>IF</th><th>THEN</th><th>Risk</th><th>Trigger</th><th>상태</th></tr></thead>
            <tbody>
              {data.rules.map((row) => (
                <tr key={row.id}>
                  <td><strong>{row.name}</strong><small className="cellSub">{row.description || "—"}</small></td>
                  <td className="mono">{row.trigger_type}</td>
                  <td className="mono">{JSON.stringify(row.conditions)}</td>
                  <td className="mono">{JSON.stringify(row.actions)}</td>
                  <td><span className={row.risk_mode === "auto_safe" ? "statePill" : "riskPill"}>{row.risk_mode}</span></td>
                  <td>{row.trigger_count}</td>
                  <td>
                    <form action={setWorkflowEnabled}>
                      <input type="hidden" name="rule_id" value={row.id} />
                      <input type="hidden" name="enabled" value={row.enabled ? "false" : "true"} />
                      <button className="ghostButton" type="submit">{row.enabled ? "ON" : "OFF"}</button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>Workflow Run History</h2>
          <span className="muted">Event → Rule → Action 실행 추적</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>Run</th><th>Rule</th><th>Event</th><th>Source</th><th>상태</th><th>Actions</th><th>오류</th><th>시작</th></tr></thead>
            <tbody>
              {data.runs.map((row) => (
                <tr key={row.id}>
                  <td className="mono">#{row.id}</td>
                  <td><strong>{row.rule_name || "삭제된 Rule"}</strong><small className="cellSub">{row.rule_id ? `rule #${row.rule_id}` : "rule removed"}</small></td>
                  <td className="mono">{row.event_type}</td>
                  <td className="mono">{row.source_event_id || "manual"}</td>
                  <td><span className={row.status === "succeeded" ? "statePill" : "riskPill"}>{row.status}</span></td>
                  <td>{row.action_count}</td>
                  <td className={row.error ? "dangerText" : ""}>{row.error || "—"}</td>
                  <td className="mono">{new Date(row.started_at).toLocaleString("ko-KR")}</td>
                </tr>
              ))}
              {!data.runs.length ? <tr><td colSpan={8} className="emptyCell">아직 Workflow 실행 이력이 없습니다.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>Scheduler</h2><span className="muted">기존 주기 작업 · legacy global scope</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>Task</th><th>Queue</th><th>주기</th><th>설명</th><th>상태</th><th>최근 enqueue</th></tr></thead>
            <tbody>
              {data.schedulers.map((row) => (
                <tr key={row.id}>
                  <td className="mono">{row.task_type}</td>
                  <td>{row.queue_name}</td>
                  <td>{row.interval_minutes}분</td>
                  <td>{row.description || "—"}</td>
                  <td><span className={row.enabled ? "statePill" : "riskPill"}>{row.enabled ? "enabled" : "disabled"}</span></td>
                  <td className="mono">{row.last_enqueued_at ? new Date(row.last_enqueued_at).toLocaleString("ko-KR") : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
