import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type JobRow, type OutboxRow, type TransitionRow } from "@/lib/api";

export default async function OperationsPage() {
  const [jobs, outbox, transitions] = await Promise.all([
    commerceGet<Collection<JobRow>>("/jobs?limit=80"),
    commerceGet<Collection<OutboxRow>>("/outbox?limit=80"),
    commerceGet<Collection<TransitionRow>>("/state-transitions?limit=80"),
  ]);

  const failedJobs = jobs.items.filter((x) => ["failed", "orphaned"].includes(x.status)).length;
  const pendingCommands = outbox.items.filter((x) => ["pending", "retry", "processing"].includes(x.status)).length;
  const deadCommands = outbox.items.filter((x) => x.status === "dead").length;

  return (
    <PageShell
      eyebrow="OPERATIONS CONTROL"
      title="운영"
      description="Queue·Outbox·Worker·상태전이를 하나의 운영관제 화면에서 추적합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>최근 Jobs</span><strong>{jobs.count}</strong><small>최근 실행 작업</small></article>
        <article className="metricCard"><span>실패 Jobs</span><strong>{failedJobs}</strong><small>failed / orphaned</small></article>
        <article className="metricCard"><span>전송중 Command</span><strong>{pendingCommands}</strong><small>pending / retry / processing</small></article>
        <article className="metricCard"><span>Dead Letter</span><strong>{deadCommands}</strong><small>수동 확인 필요</small></article>
        <article className="metricCard"><span>상태전이</span><strong>{transitions.count}</strong><small>최근 감사 이력</small></article>
      </section>

      <section className="twoCol">
        <article className="panel tablePanel">
          <div className="panelHead"><h2>Outbox Commands</h2><span className="muted">DB → Dispatcher → RQ</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>Event</th><th>대상</th><th>상태</th><th>시도</th><th>오류</th></tr></thead>
              <tbody>
                {outbox.items.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.event_type}</td>
                    <td>{row.aggregate_type} #{row.aggregate_id}</td>
                    <td><span className={row.status === "dead" ? "riskPill" : "statePill"}>{row.status}</span></td>
                    <td>{row.attempts}/{row.max_attempts}</td>
                    <td className={row.last_error ? "dangerText" : ""}>{row.last_error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>

        <article className="panel tablePanel">
          <div className="panelHead"><h2>Background Jobs</h2><span className="muted">도메인 Queue</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>작업</th><th>Queue</th><th>상태</th><th>진행</th><th>오류</th></tr></thead>
              <tbody>
                {jobs.items.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.task_type}</td>
                    <td>{row.queue}</td>
                    <td><span className={["failed","orphaned"].includes(row.status) ? "riskPill" : "statePill"}>{row.status}</span></td>
                    <td>{row.progress_pct}%</td>
                    <td className={row.error ? "dangerText" : ""}>{row.error || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead"><h2>State Transition Audit</h2><span className="muted">상태 변경 원인·행위자 추적</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>대상</th><th>이전</th><th>이후</th><th>행위자</th><th>사유</th></tr></thead>
            <tbody>
              {transitions.items.map((row) => (
                <tr key={row.id}>
                  <td>{row.entity_type} #{row.entity_id}</td>
                  <td><span className="statePill">{row.from_state || "∅"}</span></td>
                  <td><span className="statePill">{row.to_state}</span></td>
                  <td>{row.actor}</td>
                  <td>{row.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
