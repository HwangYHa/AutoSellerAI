import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type CommerceIntegrity, type JobRow, type ObservabilityStatus, type OutboxRow, type RuntimeHealth, type TransitionRow } from "@/lib/api";
import { koQueue, koStatus, koTask } from "@/lib/ko-labels";
import { recoverSafeTasks, retryDeadOutbox } from "./actions";

export default async function OperationsPage() {
  const [jobs, outbox, transitions, runtime, observability, integrity] = await Promise.all([
    commerceGet<Collection<JobRow>>("/jobs?limit=80"),
    commerceGet<Collection<OutboxRow>>("/outbox?limit=80"),
    commerceGet<Collection<TransitionRow>>("/state-transitions?limit=80"),
    commerceGet<RuntimeHealth>("/operations/runtime"),
    commerceGet<ObservabilityStatus>("/operations/observability"),
    commerceGet<CommerceIntegrity>("/operations/integrity"),
  ]);

  const failedJobs = jobs.items.filter((x) => ["failed", "orphaned"].includes(x.status)).length;
  const pendingCommands = outbox.items.filter((x) => ["pending", "retry", "processing"].includes(x.status)).length;
  const deadCommands = outbox.items.filter((x) => x.status === "dead").length;

  return (
    <PageShell
      eyebrow="운영 제어"
      title="운영"
      description="큐·아웃박스·워커·상태 전이를 하나의 운영 관제 화면에서 추적합니다."
    >
      <section className="panel runtimePanel">
        <div className="runtimeStatus">
          <div>
            <span className="eyebrow">런타임 준비 상태</span>
            <h2>
              <span className={runtime.ready ? "statePill" : "riskPill"}>
                {runtime.ready ? "준비됨" : "준비 안 됨"}
              </span>
              <span>{koStatus(runtime.status)}</span>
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
            <span className="eyebrow">데이터 무결성</span>
            <h2>PostgreSQL · Truth · Outbox 점검</h2>
          </div>
          <span className={integrity.ok ? "statePill" : "riskPill"}>
            {integrity.ok ? "정상" : `이슈 ${integrity.issue_count}건`}
          </span>
        </div>
        <div className="metricGrid">
          <article className="metricCard">
            <span>미매핑 주문품목</span>
            <strong>{integrity.unmapped_open_order_items}</strong>
            <small>product/listing variant 연결 필요</small>
          </article>
          <article className="metricCard">
            <span>Truth 위반</span>
            <strong>{integrity.offer_truth_violations + integrity.settlement_truth_violations}</strong>
            <small>Offer {integrity.offer_truth_violations} · Settlement {integrity.settlement_truth_violations}</small>
          </article>
          <article className="metricCard">
            <span>Outbox 주의</span>
            <strong>{integrity.outbox.dead + integrity.outbox.overdue + integrity.outbox.stale_processing}</strong>
            <small>dead {integrity.outbox.dead} · 지연 {integrity.outbox.overdue} · processing {integrity.outbox.stale_processing}</small>
          </article>
          <article className="metricCard">
            <span>PK Sequence</span>
            <strong>{integrity.sequences.issues.length}</strong>
            <small>{integrity.sequences.supported ? `${integrity.sequences.checked}개 검사` : "PostgreSQL 전용"}</small>
          </article>
        </div>
        <p className="muted" style={{marginTop: 12}}>
          빈 외부 식별자 {Object.values(integrity.blank_identity).reduce((sum, value) => sum + value, 0)}건 ·
          상관관계 누락 {integrity.missing_correlation.outbox + integrity.missing_correlation.tasks + integrity.missing_correlation.operations}건
        </p>
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">관측 및 모니터링</span>
            <h2>트레이스·오류 모니터링</h2>
          </div>
          <span className="muted">{observability.service_name}</span>
        </div>
        <div className="costGrid">
          <div><span>요청 ID 수집</span><strong>{observability.request_id_enabled ? "활성" : "비활성"}</strong></div>
          <div><span>Sentry 연동</span><strong>{observability.sentry_enabled ? "활성" : "비활성"}</strong></div>
          <div><span>Sentry 샘플링 비율</span><strong>{Math.round(observability.sentry_traces_sample_rate * 100)}%</strong></div>
          <div><span>OpenTelemetry</span><strong>{observability.otel_enabled ? "활성" : observability.otel_requested ? "설정 오류" : "비활성"}</strong></div>
          <div><span>OTLP 엔드포인트</span><strong>{observability.otel_endpoint_configured ? "설정됨" : "설정되지 않음"}</strong></div>
          <div><span>기본 개인정보 전송</span><strong>{observability.send_default_pii ? "켜짐" : "꺼짐"}</strong></div>
        </div>
      </section>

      <section className="metricGrid">
        <article className="metricCard"><span>최근 작업</span><strong>{jobs.count}</strong><small>최근 실행 작업</small></article>
        <article className="metricCard"><span>실패 작업</span><strong>{failedJobs}</strong><small>실패 / 고아 작업</small></article>
        <article className="metricCard"><span>처리 중 명령</span><strong>{pendingCommands}</strong><small>대기 / 재시도 / 처리 중</small></article>
        <article className="metricCard"><span>데드 레터</span><strong>{deadCommands}</strong><small>수동 확인 필요</small></article>
        <article className="metricCard"><span>상태전이</span><strong>{transitions.count}</strong><small>최근 감사 이력</small></article>
      </section>

      <section className="twoCol">
        <article className="panel tablePanel">
          <div className="panelHead"><h2>아웃박스 명령 목록</h2><span className="muted">DB → 디스패처 → RQ</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>이벤트</th><th>대상</th><th>상태</th><th>시도 횟수</th><th>오류</th><th>조치</th></tr></thead>
              <tbody>
                {outbox.items.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.event_type}</td>
                    <td>{row.aggregate_type} #{row.aggregate_id}</td>
                    <td><span className={row.status === "dead" ? "riskPill" : "statePill"}>{koStatus(row.status)}</span></td>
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
          <div className="panelHead"><h2>백그라운드 작업 목록</h2><span className="muted">도메인 큐</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>작업</th><th>큐</th><th>상태</th><th>진행률</th><th>오류</th></tr></thead>
              <tbody>
                {jobs.items.map((row) => (
                  <tr key={row.id}>
                    <td><strong>{koTask(row.task_type)}</strong><small className="cellSub mono">{row.task_type}</small></td>
                    <td>{koQueue(row.queue)}</td>
                    <td><span className={["failed","orphaned"].includes(row.status) ? "riskPill" : "statePill"}>{koStatus(row.status)}</span></td>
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
        <div className="panelHead"><h2>상태 변경 감사 이력</h2><span className="muted">상태 변경 원인·행위자 추적</span></div>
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
