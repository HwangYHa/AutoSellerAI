import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type JobRow, type ObservabilityStatus, type OutboxRow, type RuntimeHealth, type TransitionRow } from "@/lib/api";
import { recoverSafeTasks, retryDeadOutbox } from "./actions";

export default async function OperationsPage() {
  const [jobs, outbox, transitions, runtime, observability] = await Promise.all([
    commerceGet<Collection<JobRow>>("/jobs?limit=80"),
    commerceGet<Collection<OutboxRow>>("/outbox?limit=80"),
    commerceGet<Collection<TransitionRow>>("/state-transitions?limit=80"),
    commerceGet<RuntimeHealth>("/operations/runtime"),
    commerceGet<ObservabilityStatus>("/operations/observability"),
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
      <section className="panel runtimePanel">
        <div className="runtimeStatus">
          <div>
            <span className="eyebrow">RUNTIME READINESS</span>
            <h2>
              <span className={runtime.ready ? "statePill" : "riskPill"}>
                {runtime.ready ? "READY" : "NOT READY"}
              </span>
              <span>{runtime.status}</span>
            </h2>
            <p className="muted">
              PostgreSQL {runtime.database.status} · Redis {runtime.redis.status} ·
              RQ {runtime.rq.worker_count} workers · Task journal {runtime.tasks.status}
            </p>
          </div>
          <form action={recoverSafeTasks}>
            <button className="ghostButton" type="submit">안전 작업 복구</button>
          </form>
        </div>
        {runtime.tasks.requires_operator_attention ? (
          <div className="runtimeAttention">
            <strong>운영 주의</strong>
            <span>
              stale running {runtime.tasks.stale_running} · stale queued {runtime.tasks.stale_queued} ·
              최근 실패 {runtime.tasks.failed_24h} · orphaned {runtime.tasks.orphaned_24h}
            </span>
            <small>{runtime.tasks.reason || "Task journal 확인 필요"}</small>
          </div>
        ) : null}
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">OBSERVABILITY</span>
            <h2>Trace · Error Monitoring</h2>
          </div>
          <span className="muted">{observability.service_name}</span>
        </div>
        <div className="costGrid">
          <div><span>Request ID</span><strong>{observability.request_id_enabled ? "Enabled" : "Disabled"}</strong></div>
          <div><span>Sentry</span><strong>{observability.sentry_enabled ? "Enabled" : "Disabled"}</strong></div>
          <div><span>Sentry Trace</span><strong>{Math.round(observability.sentry_traces_sample_rate * 100)}%</strong></div>
          <div><span>OpenTelemetry</span><strong>{observability.otel_enabled ? "Enabled" : observability.otel_requested ? "Misconfigured" : "Disabled"}</strong></div>
          <div><span>OTLP Endpoint</span><strong>{observability.otel_endpoint_configured ? "Configured" : "Not configured"}</strong></div>
          <div><span>Default PII</span><strong>{observability.send_default_pii ? "ON" : "OFF"}</strong></div>
        </div>
      </section>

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
              <thead><tr><th>Event</th><th>대상</th><th>상태</th><th>시도</th><th>오류</th><th>조치</th></tr></thead>
              <tbody>
                {outbox.items.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.event_type}</td>
                    <td>{row.aggregate_type} #{row.aggregate_id}</td>
                    <td><span className={row.status === "dead" ? "riskPill" : "statePill"}>{row.status}</span></td>
                    <td>{row.attempts}/{row.max_attempts}</td>
                    <td className={row.last_error ? "dangerText" : ""}>{row.last_error || "—"}</td>
                    <td>
                      {row.status === "dead" ? (
                        <form action={retryDeadOutbox}>
                          <input type="hidden" name="event_id" value={row.id} />
                          <button className="ghostButton" type="submit">재시도</button>
                        </form>
                      ) : "—"}
                    </td>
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
