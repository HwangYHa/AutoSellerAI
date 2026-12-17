import { PageShell } from "@/components/page-shell";
import { commerceGet, type ApprovalRow, type Collection } from "@/lib/api";
import { koAction, koRisk, koStatus } from "@/lib/ko-labels";
import { approveAndQueue, queueApproved, rejectApproval } from "./actions";

const executable = new Set([
  "marketplace.price.update",
  "marketplace.stock.update",
  "marketplace.tracking.register",
  "marketplace.publish",
  "supplier.order",
  "supplier.offer.switch",
]);

function dateText(value: string | null) {
  return value ? new Date(value).toLocaleString("ko-KR") : "—";
}

export default async function ApprovalsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [data, params] = await Promise.all([
    commerceGet<Collection<ApprovalRow>>("/approvals?status=actionable&limit=200"),
    searchParams,
  ]);
  const pending = data.items.filter((row) => row.status === "pending").length;
  const approved = data.items.filter((row) => row.status === "approved").length;
  const highRisk = data.items.filter((row) => ["high", "critical"].includes(row.risk_level)).length;
  const notice = typeof params.notice === "string" ? params.notice : "";
  const error = typeof params.error === "string" ? params.error : "";

  return (
    <PageShell
      eyebrow="사람 검토 기반 실행"
      title="승인 작업함"
      description="AI·Workflow·운영 자동화가 제안한 외부 변경을 검토한 뒤 승인 → Outbox → Queue → Worker 순서로 실행합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>처리 가능</span><strong>{data.count}</strong><small>승인 대기 + 승인 완료</small></article>
        <article className="metricCard"><span>승인 대기</span><strong>{pending}</strong><small>사람 검토 필요</small></article>
        <article className="metricCard"><span>실행 대기</span><strong>{approved}</strong><small>큐 재시도 가능</small></article>
        <article className="metricCard"><span>높은 위험도</span><strong>{highRisk}</strong><small>고위험 외부 변경</small></article>
      </section>

      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="panel approvalSafety">
        <span className="eyebrow">실행 안전성</span>
        <h2>승인했다고 즉시 외부 API를 호출하지 않습니다.</h2>
        <p>
          승인 내용의 페이로드 해시를 고정한 뒤 트랜잭션 아웃박스에 명령를 저장하고,
          Worker가 테넌트·승인 상태·페이로드 해시·멱등성를 다시 검증한 뒤에만 마켓 API를 호출합니다.
        </p>
        <div className="pipeline">
          <span>Proposal</span><i>→</i><span>Approval</span><i>→</i><span>Outbox</span><i>→</i><span>Queue</span><i>→</i><span>Worker</span>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>승인할 작업 목록</h2>
          <span className="muted">approved 상태는 Queue 실패 시 재시도할 수 있습니다.</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>ID</th><th>Risk</th><th>Action</th><th>요약</th><th>AI 근거</th><th>요청자</th>
                <th>상태</th><th>요청시각</th><th>만료</th><th>작업</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => {
                const canExecute = executable.has(row.action_type);
                return (
                  <tr key={row.id}>
                    <td className="mono">#{row.id}</td>
                    <td><span className={["high","critical"].includes(row.risk_level) ? "riskPill" : "statePill"}>{koRisk(row.risk_level)}</span></td>
                    <td><strong>{koAction(row.action_type)}</strong><small className="cellSub mono">{row.action_type}</small></td>
                    <td>
                      <strong>{row.summary || "요약 없음"}</strong>
                      <small className="cellSub">{row.entity_type} #{row.entity_id}</small>
                    </td>
                    <td>
                      {row.confidence_score !== null ? (
                        <>
                          <strong>신뢰 {row.confidence_score}</strong>
                          <small className="cellSub">
                            우선 {row.priority_score ?? "—"} · 기대효과 {(row.expected_benefit_bps / 100).toFixed(1)}%
                          </small>
                          {row.proposal_source ? <small className="cellSub">{row.proposal_source}</small> : null}
                        </>
                      ) : (
                        <span className="muted">규칙/수동 요청</span>
                      )}
                    </td>
                    <td>{row.requested_by || "—"}</td>
                    <td><span className={row.status === "approved" ? "statePill" : "riskPill"}>{koStatus(row.status)}</span></td>
                    <td className="mono">{dateText(row.requested_at)}</td>
                    <td className="mono">{dateText(row.expires_at)}</td>
                    <td>
                      <div className="approvalActions">
                        {row.status === "pending" && canExecute ? (
                          <form action={approveAndQueue}>
                            <input type="hidden" name="approval_id" value={row.id} />
                            <button className="primaryButton" type="submit">승인 후 실행</button>
                          </form>
                        ) : null}
                        {row.status === "approved" && canExecute ? (
                          <form action={queueApproved}>
                            <input type="hidden" name="approval_id" value={row.id} />
                            <button className="primaryButton" type="submit">큐 재시도</button>
                          </form>
                        ) : null}
                        {row.status === "pending" ? (
                          <form action={rejectApproval}>
                            <input type="hidden" name="approval_id" value={row.id} />
                            <button className="dangerButton" type="submit">거절</button>
                          </form>
                        ) : null}
                        {!canExecute ? <span className="muted">현재 실행 미지원</span> : null}
                      </div>
                    </td>
                  </tr>
                );
              })}
              {!data.items.length ? (
                <tr><td colSpan={10} className="emptyCell">현재 처리할 승인 요청이 없습니다.</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
