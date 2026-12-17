import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type AutomationBoard,
  type CommerceIntelligence,
  type WorkflowCatalog,
} from "@/lib/api";
import { WorkflowVisualBuilder } from "./workflow-builder";
import { koQueue, koStatus, koTask } from "@/lib/ko-labels";
import {
  reconcileOrderMapping,
  refreshLearningSignals,
  runAdAttribution,
  syncSupplierOffers,
} from "./actions";

export default async function AutomationPage() {
  const [data, catalog, intelligence] = await Promise.all([
    commerceGet<AutomationBoard>("/automation"),
    commerceGet<WorkflowCatalog>("/automation/catalog"),
    commerceGet<CommerceIntelligence>("/automation/commerce-intelligence"),
  ]);

  return (
    <PageShell
      eyebrow="자동화 · 시각적 워크플로우"
      title="자동화 워크플로우"
      description="WHEN → IF → THEN을 화면에서 조립하고, 안전 작업은 자동 실행하되 외부 가격·재고·송장 변경은 Approval → Outbox → Worker 경계를 유지합니다."
    >
      <section className="metricGrid">
        <article className="metricCard">
          <span>워크플로우</span>
          <strong>{data.metrics.workflow_rules}</strong>
          <small>활성 {data.metrics.enabled_rules}개</small>
        </article>
        <article className="metricCard">
          <span>스케줄러</span>
          <strong>{data.metrics.scheduler_rules}</strong>
          <small>활성 {data.metrics.enabled_schedulers}개</small>
        </article>
        <article className="metricCard">
          <span>작업 제안</span>
          <strong>{data.metrics.action_proposals}</strong>
          <small>AI / 워크플로우 제안</small>
        </article>
        <article className="metricCard">
          <span>승인 대기</span>
          <strong>{data.metrics.pending_approvals}</strong>
          <small>외부 변경 전 검토</small>
        </article>
        <article className="metricCard">
          <span>워크플로우 실행 이력</span>
          <strong>{data.metrics.workflow_runs}</strong>
          <small>
            실패 {data.metrics.failed_runs} · 부분 {data.metrics.partial_runs}
          </small>
        </article>
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">확정 실적 피드백 루프</span>
            <h2>공급처 → 주문 → 광고비 → 학습 자동화</h2>
          </div>
          <span className="statePill">
            학습 가능 Offer {intelligence.learning.eligible_offer_count}
          </span>
        </div>
        <div className="metricGrid">
          <article className="metricCard">
            <span>광고 관측값</span>
            <strong>{intelligence.ad_attribution.observations}</strong>
            <small>귀속 {intelligence.ad_attribution.attributed} · 대기 {intelligence.ad_attribution.pending}</small>
          </article>
          <article className="metricCard">
            <span>광고비 검토 필요</span>
            <strong>{intelligence.ad_attribution.ambiguous + intelligence.ad_attribution.unmatched}</strong>
            <small>모호 {intelligence.ad_attribution.ambiguous} · 미매칭 {intelligence.ad_attribution.unmatched}</small>
          </article>
          <article className="metricCard">
            <span>확정 학습 신호</span>
            <strong>{intelligence.learning.signal_count}</strong>
            <small>Offer {intelligence.learning.offer_count}개</small>
          </article>
          <article className="metricCard">
            <span>관측 광고비</span>
            <strong>₩{intelligence.ad_attribution.observed_spend_krw.toLocaleString("ko-KR")}</strong>
            <small>exact attribution 전용</small>
          </article>
        </div>
        <div className="actionRow" style={{marginTop: 14}}>
          <form action={syncSupplierOffers}>
            <button className="ghostButton" type="submit">공급처 Offer 동기화</button>
          </form>
          <form action={reconcileOrderMapping}>
            <button className="ghostButton" type="submit">주문 자동 매핑</button>
          </form>
          <form action={runAdAttribution}>
            <button className="ghostButton" type="submit">광고비 귀속 실행</button>
          </form>
          <form action={refreshLearningSignals}>
            <button className="ghostButton" type="submit">확정 실적 학습 갱신</button>
          </form>
        </div>
        <p className="muted" style={{marginTop: 12}}>
          자동학습은 confirmed 정산만 사용하며, 공급처 후보 자동선택은 충분한 확정 표본이 있을 때만 tie-breaker로 작동합니다.
        </p>
      </section>

      <section className="schedulerQuickGrid" aria-label="스케줄러 작업 요약">
        {data.schedulers.slice(0, 10).map((row) => (
          <article className="schedulerQuickCard" key={row.id}>
            <div className="schedulerQuickCardTop">
              <strong>{koTask(row.task_type)}</strong>
              <span className={row.enabled ? "statePill" : "riskPill"}>{row.enabled ? "실행" : "중지"}</span>
            </div>
            <small>{row.description || "주기 자동화 작업"}</small>
            <span className="mono">{koQueue(row.queue_name)} · {row.interval_minutes}분</span>
          </article>
        ))}
      </section>

      <section className="panel workflowSafetyIntro">
        <div className="panelHead">
          <div>
            <span className="eyebrow">실행 경계 정책</span>
            <h2>화면에서 자동화를 만들되, 위험 작업은 우회할 수 없습니다.</h2>
          </div>
          <span className="statePill">Commerce OS Safety Gate</span>
        </div>
        <div className="workflowSafetyIntroGrid">
          <div>
            <span>WHEN</span>
            <strong>실제 도메인 이벤트</strong>
            <small>주문·재고·클레임·정산·배송 이벤트 카탈로그에서 선택</small>
          </div>
          <div>
            <span>IF</span>
            <strong>검증된 데이터 필드</strong>
            <small>Trigger가 실제 제공하는 필드만 조건식으로 저장 가능</small>
          </div>
          <div>
            <span>THEN</span>
            <strong>이벤트 값 동적 바인딩</strong>
            <small>이벤트 값을 다음 Task/Proposal payload에 안전하게 전달</small>
          </div>
          <div>
            <span>SAFETY</span>
            <strong>승인 경계 유지</strong>
            <small>가격·재고·송장 등 외부 변경은 승인 없이 Worker로 갈 수 없음</small>
          </div>
        </div>
      </section>

      <WorkflowVisualBuilder data={data} catalog={catalog} />

      <section className="panel tablePanel workflowRunPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">실행 이력</span>
            <h2>워크플로우 실행 이력</h2>
          </div>
          <span className="muted">Event → Rule → Action 실행 추적</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>실행 번호</th>
                <th>규칙</th>
                <th>이벤트</th>
                <th>출처</th>
                <th>상태</th>
                <th>작업 수</th>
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
                  <td className="mono">{row.source_event_id || "수동"}</td>
                  <td>
                    <span
                      className={
                        row.status === "succeeded"
                          ? "statePill"
                          : "riskPill"
                      }
                    >
                      {koStatus(row.status)}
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
            <span className="eyebrow">예약 작업</span>
            <h2>스케줄러</h2>
          </div>
          <span className="muted">기존 주기 작업 · 전역 범위</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>작업</th>
                <th>큐</th>
                <th>주기</th>
                <th>설명</th>
                <th>상태</th>
                <th>최근 등록</th>
              </tr>
            </thead>
            <tbody>
              {data.schedulers.map((row) => (
                <tr key={row.id}>
                  <td><strong>{koTask(row.task_type)}</strong><small className="cellSub mono">{row.task_type}</small></td>
                  <td>{koQueue(row.queue_name)}</td>
                  <td>{row.interval_minutes}분</td>
                  <td>{row.description || "—"}</td>
                  <td>
                    <span className={row.enabled ? "statePill" : "riskPill"}>
                      {row.enabled ? "활성" : "비활성"}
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
