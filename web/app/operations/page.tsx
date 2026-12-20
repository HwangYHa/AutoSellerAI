import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type Collection, type JobRow, type ObservabilityStatus, type OperationsBriefing, type OutboxRow, type RuntimeHealth, type TransitionRow } from "@/lib/api";
import { koQueue, koStatus, koTask } from "@/lib/ko-labels";
import { recoverSafeTasks, retryDeadOutbox, pruneMissingFailedRegistry } from "./actions";

type JournalDiagnostics = {
  stale_queued: number; stale_running: number; failed_24h: number;
  by_type: Array<{ task_type: string; count: number }>;
  recent: Array<{ id: number; task_type: string; queue: string; status: string;
    category: string; created_at: string | null }>;
};

function fallback<T>(result: PromiseSettledResult<T>, defaultValue: T): T {
  if (result.status === "fulfilled") return result.value;
  const err = result.reason as { digest?: string } | null;
  // Auth/role redirects from Next.js must propagate, not be swallowed.
  if (err?.digest?.startsWith("NEXT_REDIRECT")) throw result.reason;
  return defaultValue;
}

export default async function OperationsPage({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string; error?: string; view?: string }>;
}) {
  // Require a valid session independently of optional monitoring APIs.
  await commerceGet<AuthMe>("/auth/me");
  const params = await searchParams;
  const view = ["all", "failed", "active", "completed"].includes(params.view || "") ? params.view : "all";
  const settled = await Promise.allSettled([
    commerceGet<Collection<JobRow>>("/jobs?limit=80"),
    commerceGet<Collection<OutboxRow>>("/outbox?limit=80"),
    commerceGet<Collection<TransitionRow>>("/state-transitions?limit=80"),
    commerceGet<RuntimeHealth>("/operations/runtime"),
    commerceGet<ObservabilityStatus>("/operations/observability"),
    commerceGet<OperationsBriefing>("/operations/briefing"),
    commerceGet<JournalDiagnostics>("/operations/tasks/diagnostics"),
  ] as const);
  const [j, o, t, r, v, b, d] = settled;
  const names = ["작업", "아웃박스", "상태 이력", "런타임", "모니터링", "이상징후", "작업 진단"];
  const failedSections = settled
    .map((value, index) => value.status === "rejected" ? names[index] : "")
    .filter(Boolean);
  const jobs = fallback(j, { items: [], count: 0, limit: 80, offset: 0 });
  const outbox = fallback(o, { items: [], count: 0, limit: 80, offset: 0 });
  const transitions = fallback(t, { items: [], count: 0, limit: 80, offset: 0 });
  const runtime = fallback(r, {
    ok: false, ready: false, status: "unavailable", checked_at: "",
    database: { status: "확인 불가" }, redis: { status: "확인 불가" },
    rq: { status: "unavailable", worker_count: 0, worker_names: [], queues: {} },
    tasks: { status: "unavailable", active: 0, stale_queued: 0, stale_running: 0,
      failed_24h: 0, orphaned_24h: 0, reason: "런타임 API 응답 없음", requires_operator_attention: true },
    configuration: { status: "unavailable", checks: {},
      missing_or_invalid: [], critical_missing: [] },
  } satisfies RuntimeHealth);
  const observability = fallback(v, {
    service_name: "확인 불가", sentry_enabled: false,
    sentry_traces_sample_rate: 0, otel_enabled: false,
    otel_requested: false, otel_endpoint_configured: false,
    request_id_enabled: false, send_default_pii: false,
  } satisfies ObservabilityStatus);
  const briefing = fallback(b, {
    ok: false, tenant_id: 1, generated_at: "", status: "attention",
    critical_count: 0, warning_count: 0, attention_category_count: 0,
    cards: [], attention: [], blocked_actions: [], guardrail_policy: {},
  } satisfies OperationsBriefing);
  const diagnostic = fallback(d, null as JournalDiagnostics | null);
  const unavailable = (index: number, value: number) =>
    settled[index].status === "rejected" ? "확인 불가" : String(value);

  const failedJobs = jobs.items.filter((x) => ["failed", "orphaned"].includes(x.status)).length;
  const pendingCommands = outbox.items.filter((x) => ["pending", "retry", "processing"].includes(x.status)).length;
  const deadCommands = outbox.items.filter((x) => x.status === "dead").length;

  return (
    <PageShell
      eyebrow="운영 제어"
      title="운영"
      description="큐·아웃박스·워커·상태 전이를 하나의 운영 관제 화면에서 추적합니다."
    >
      {params.notice ? <div className="noticeBanner">{params.notice}</div> : null}
      {params.error ? <div role="alert" className="errorBanner">{params.error}</div> : null}
      {failedSections.length ? <div role="alert" className="errorBanner">
        일부 운영 API 응답이 실패했습니다: {failedSections.join(" · ")}.
        다른 섹션은 계속 사용할 수 있습니다. API 로그를 확인하세요.
      </div> : null}
      <section className="panel runtimePanel">
        <div className="runtimeStatus">
          <div>
            <span className="eyebrow">런타임 준비 상태</span>
            <h2>
              <span className={runtime.ready ? "statePill" : "riskPill"}>
                {r.status === "rejected" ? "확인 불가" : runtime.ready ? "준비됨" : "준비 안 됨"}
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

      <section className="panel journalPanel" style={{ marginTop: 18 }}>
        <div className="panelHead">
          <div><span className="eyebrow">작업 기록 · 안전 복구</span><h2>Stale / 실패 작업 진단</h2></div>
          <Link href="/help">운영 가이드</Link>
        </div>
        <p className="muted">실패 기록을 삭제하지 않습니다. 안전 복구는 RQ의 실제 상태를 대조하며, 실발주·상품등록 같은 위험 작업은 재실행하지 않습니다.</p>
        <div className="metricGrid">
          <article className="metricCard"><span>장시간 대기</span><strong>{diagnostic ? diagnostic.stale_queued : "확인 불가"}</strong></article>
          <article className="metricCard"><span>장시간 실행</span><strong>{diagnostic ? diagnostic.stale_running : "확인 불가"}</strong></article>
          <article className="metricCard"><span>최근 24시간 실패</span><strong>{diagnostic ? diagnostic.failed_24h : "확인 불가"}</strong></article>
        </div>
        <div className="journalActions">
          <form action={recoverSafeTasks}><button className="ghostButton" type="submit">안전 작업 상태 대조·복구</button></form>
          <form action={pruneMissingFailedRegistry}><button className="ghostButton" type="submit">깨진 실패 큐 참조 정리</button></form>
        </div>
        {diagnostic?.by_type.length ? (
          <div className="tableWrap"><table>
            <thead><tr><th>작업 유형</th><th>24시간 실패 수</th></tr></thead>
            <tbody>{diagnostic.by_type.map((row) => (
              <tr key={row.task_type}><td>{koTask(row.task_type)} <small className="cellSub mono">{row.task_type}</small></td><td>{row.count}</td></tr>
            ))}</tbody>
          </table></div>
        ) : <p className="muted">{diagnostic ? "집계된 최근 실패 작업이 없습니다." : "진단 정보를 불러오지 못했습니다."}</p>}
        {diagnostic?.recent.length ? (
          <details className="journalDetails"><summary>최근 오류 분류 ({diagnostic.recent.length}건)</summary>
            <div className="tableWrap"><table>
              <thead><tr><th>ID</th><th>작업</th><th>상태</th><th>오류 분류</th><th>시각(UTC)</th></tr></thead>
              <tbody>{diagnostic.recent.map((item) => (
                <tr key={item.id}><td>#{item.id}</td><td>{koTask(item.task_type)}</td><td>{koStatus(item.status)}</td><td>{item.category}</td><td>{item.created_at || "—"}</td></tr>
              ))}</tbody>
            </table></div>
          </details>
        ) : null}
      </section>
      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">오늘 확인할 운영 이상징후</span>
            <h2>
              <span className={briefing.status === "healthy" ? "statePill" : "riskPill"}>
                {briefing.status === "healthy" ? "정상" : briefing.status === "critical" ? "긴급 확인" : "확인 필요"}
              </span>
            </h2>
          </div>
          <span className="muted">
            긴급 {briefing.critical_count} · 경고 {briefing.warning_count} · 범주 {briefing.attention_category_count}
          </span>
        </div>
        <div className="metricGrid">
          {briefing.cards.map((card) => (
            <article className="metricCard" key={card.code}>
              <span>{card.title}</span>
              <strong>{card.count}</strong>
              <small>{card.message}</small>
              {card.count > 0 ? <Link href={card.href}>확인하기 →</Link> : null}
            </article>
          ))}
        </div>
        {briefing.blocked_actions.length ? (
          <div className="runtimeAttention">
            <strong>위험 작업 Guardrail 차단 중</strong>
            <span>
              {briefing.blocked_actions.map((row) => row.action_type + ": " + row.reasons.join(", ")).join(" · ")}
            </span>
          </div>
        ) : null}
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
        <article className="metricCard"><span>최근 작업</span><strong>{unavailable(0, jobs.count)}</strong><small>최근 실행 작업</small></article>
        <article className="metricCard"><span>실패 작업</span><strong>{unavailable(0, failedJobs)}</strong><small>실패 / 고아 작업</small></article>
        <article className="metricCard"><span>처리 중 명령</span><strong>{unavailable(1, pendingCommands)}</strong><small>대기 / 재시도 / 처리 중</small></article>
        <article className="metricCard"><span>데드 레터</span><strong>{unavailable(1, deadCommands)}</strong><small>수동 확인 필요</small></article>
        <article className="metricCard"><span>상태전이</span><strong>{unavailable(2, transitions.count)}</strong><small>최근 감사 이력</small></article>
      </section>

      <section className="panel playautoConsole">
        <div className="panelHead"><h2>통합 작업관리</h2><Link href="/quick-collect" className="ghostButton">퀵수집 시작</Link></div>
        <nav className="statusTabs" aria-label="최근 작업 상태 필터">
          {([
            ["all", "전체"], ["failed", "실패·고아"], ["active", "진행·대기"], ["completed", "완료"],
          ] as const).map(([code, name]) =>
            <Link className={view === code ? "statusTab statusTabActive" : "statusTab"}
              href={`/operations?view=${code}`} key={code}>{name}</Link>)}
        </nav>
        <p className="muted">조회 범위는 최근 80개 작업입니다. 오래된 실패는 위 작업 저널에서 분류별로 확인하세요.</p>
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
                {jobs.items.filter((row) => view === "all" || (view === "failed" && ["failed","orphaned"].includes(row.status)) || (view === "active" && ["queued","running"].includes(row.status)) || (view === "completed" && ["succeeded","cancelled"].includes(row.status))).map((row) => (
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
