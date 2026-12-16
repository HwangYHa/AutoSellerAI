import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type AutomationBoard,
  type WorkflowCatalog,
} from "@/lib/api";
import { WorkflowVisualBuilder } from "./workflow-builder";

export default async function AutomationPage() {
  const [data, catalog] = await Promise.all([
    commerceGet<AutomationBoard>("/automation"),
    commerceGet<WorkflowCatalog>("/automation/catalog"),
  ]);

  return (
    <PageShell
      eyebrow="AUTOMATION · VISUAL WORKFLOW"
      title="자동화 Workflow"
      description="WHEN → IF → THEN을 화면에서 조립하고, 안전 Task는 자동 실행하되 외부 가격·재고·송장 변경은 Approval → Outbox → Worker 경계를 유지합니다."
    >
      <section className="metricGrid">
        <article className="metricCard">
          <span>Workflow</span>
          <strong>{data.metrics.workflow_rules}</strong>
          <small>{data.metrics.enabled_rules} enabled</small>
        </article>
        <article className="metricCard">
          <span>Scheduler</span>
          <strong>{data.metrics.scheduler_rules}</strong>
          <small>{data.metrics.enabled_schedulers} enabled</small>
        </article>
        <article className="metricCard">
          <span>Action Proposal</span>
          <strong>{data.metrics.action_proposals}</strong>
          <small>AI / Workflow 제안</small>
        </article>
        <article className="metricCard">
          <span>승인 대기</span>
          <strong>{data.metrics.pending_approvals}</strong>
          <small>외부 변경 전 검토</small>
        </article>
        <article className="metricCard">
          <span>Workflow Runs</span>
          <strong>{data.metrics.workflow_runs}</strong>
          <small>
            실패 {data.metrics.failed_runs} · 부분 {data.metrics.partial_runs}
          </small>
        </article>
      </section>

      <section className="panel workflowSafetyIntro">
        <div className="panelHead">
          <div>
            <span className="eyebrow">EXECUTION BOUNDARY</span>
            <h2>화면에서 자동화를 만들되, 위험 작업은 우회할 수 없습니다.</h2>
          </div>
          <span className="statePill">Commerce OS Safety Gate</span>
        </div>
        <div className="workflowSafetyIntroGrid">
          <div>
            <span>WHEN</span>
            <strong>실제 Domain Event</strong>
            <small>주문·재고·클레임·정산·배송 이벤트 카탈로그에서 선택</small>
          </div>
          <div>
            <span>IF</span>
            <strong>검증된 Fact Field</strong>
            <small>Trigger가 실제 제공하는 필드만 조건식으로 저장 가능</small>
          </div>
          <div>
            <span>THEN</span>
            <strong>$fact 동적 바인딩</strong>
            <small>이벤트 값을 다음 Task/Proposal payload에 안전하게 전달</small>
          </div>
          <div>
            <span>SAFETY</span>
            <strong>Approval 경계 유지</strong>
            <small>가격·재고·송장 등 외부 변경은 승인 없이 Worker로 갈 수 없음</small>
          </div>
        </div>
      </section>

      <WorkflowVisualBuilder data={data} catalog={catalog} />

      <section className="panel tablePanel workflowRunPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">EXECUTION JOURNAL</span>
            <h2>Workflow Run History</h2>
          </div>
          <span className="muted">Event → Rule → Action 실행 추적</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>Run</th>
                <th>Rule</th>
                <th>Event</th>
                <th>Source</th>
                <th>상태</th>
                <th>Actions</th>
                <th>오류</th>
                <th>시작</th>
              </tr>
            </thead>
            <tbody>
              {data.runs.map((row) => (
                <tr key={row.id}>
                  <td className="mono">#{row.id}</td>
                  <td>
                    <strong>{row.rule_name || "삭제된 Rule"}</strong>
                    <small className="cellSub">
                      {row.rule_id ? `rule #${row.rule_id}` : "rule removed"}
                    </small>
                  </td>
                  <td className="mono">{row.event_type}</td>
                  <td className="mono">{row.source_event_id || "manual"}</td>
                  <td>
                    <span
                      className={
                        row.status === "succeeded"
                          ? "statePill"
                          : "riskPill"
                      }
                    >
                      {row.status}
                    </span>
                  </td>
                  <td>{row.action_count}</td>
                  <td className={row.error ? "dangerText" : ""}>
                    {row.error || "—"}
                  </td>
                  <td className="mono">
                    {new Date(row.started_at).toLocaleString("ko-KR")}
                  </td>
                </tr>
              ))}
              {!data.runs.length ? (
                <tr>
                  <td colSpan={8} className="emptyCell">
                    아직 Workflow 실행 이력이 없습니다.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel workflowSchedulerPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">SCHEDULED OPERATIONS</span>
            <h2>Scheduler</h2>
          </div>
          <span className="muted">기존 주기 작업 · legacy global scope</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>Task</th>
                <th>Queue</th>
                <th>주기</th>
                <th>설명</th>
                <th>상태</th>
                <th>최근 enqueue</th>
              </tr>
            </thead>
            <tbody>
              {data.schedulers.map((row) => (
                <tr key={row.id}>
                  <td className="mono">{row.task_type}</td>
                  <td>{row.queue_name}</td>
                  <td>{row.interval_minutes}분</td>
                  <td>{row.description || "—"}</td>
                  <td>
                    <span className={row.enabled ? "statePill" : "riskPill"}>
                      {row.enabled ? "enabled" : "disabled"}
                    </span>
                  </td>
                  <td className="mono">
                    {row.last_enqueued_at
                      ? new Date(row.last_enqueued_at).toLocaleString("ko-KR")
                      : "—"}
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
