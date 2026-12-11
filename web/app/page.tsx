import { PageShell } from "@/components/page-shell";
import { commerceGet, type Overview, type RoadmapBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

export default async function OverviewPage() {
  const [data, roadmap] = await Promise.all([\n    commerceGet<Overview>("/overview"),\n    commerceGet<RoadmapBoard>("/roadmap"),\n  ]);
  const metrics = [
    ["통합 상품", won.format(data.metrics.products), "현재 운영 상품"],
    ["판매중 Listing", won.format(data.metrics.active_listings), "쿠팡·스마트스토어"],
    ["처리중 주문", won.format(data.metrics.open_orders), "완료·취소 제외"],
    ["누적 매출", `₩${won.format(data.metrics.revenue_krw)}`, "정산 원장 기준"],
    ["순이익", `₩${won.format(data.metrics.profit_krw)}`, "비용 반영"],
  ];

  return (
    <PageShell
      eyebrow="COMMERCE CONTROL CENTER"
      title="오늘의 운영 현황"
      description="판매채널·공급처·주문·마진·자동화 상태를 한 화면에서 확인합니다."
    >
      <section className="metricGrid">
        {metrics.map(([label, value, caption]) => (
          <article className="metricCard" key={label}>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{caption}</small>
          </article>
        ))}
      </section>

      <section className="twoCol">
        <article className="panel">
          <div className="panelHead">
            <div>
              <span className="eyebrow">ACTION REQUIRED</span>
              <h2>지금 처리할 일</h2>
            </div>
          </div>
          <div className="attentionList">
            <div><span>승인 대기</span><strong>{data.attention.pending_approvals}</strong></div>
            <div><span>실패 작업</span><strong>{data.attention.failed_tasks}</strong></div>
            <div><span>전송 대기 Command</span><strong>{data.attention.pending_outbox}</strong></div>
          </div>
        </article>

        <article className="panel accentPanel">
          <span className="eyebrow">AUTOMATION FABRIC</span>
          <h2>Commerce OS v4</h2>
          <p>
            PostgreSQL → Transactional Outbox → Dispatcher → 도메인 Queue → Worker →
            Marketplace/Supplier Adapter 순서로 작업을 처리합니다.
          </p>
          <div className="pipeline">
            <span>DB</span><i>→</i><span>Outbox</span><i>→</i><span>Queue</span><i>→</i><span>Worker</span>
          </div>
        </article>
      </section>

      <section className="panel roadmapPanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">BUILD PROGRESS</span>
            <h2>AutoSellerAI 개발 진행률</h2>
          </div>
          <strong className="roadmapPercent">{roadmap.overall_percent.toFixed(1)}%</strong>
        </div>
        <div className="progressTrack" aria-label="AutoSellerAI 개발 진행률">
          <div className="progressFill" style={{width: `${roadmap.overall_percent}%`}} />
        </div>
        <div className="roadmapSummary">
          <span>{roadmap.completed_phases}/{roadmap.phase_count} 단계 완료</span>
          <span>기준일 {roadmap.updated_at}</span>
          <span>{roadmap.note}</span>
        </div>

        <div className="roadmapGrid">
          {roadmap.phases.map((phase) => (
            <article className="roadmapPhase" key={phase.key}>
              <div className="roadmapPhaseHead">
                <strong>{phase.name}</strong>
                <span className={phase.completion >= 100 ? "statePill" : "riskPill"}>
                  {phase.completion}%
                </span>
              </div>
              <div className="miniProgressTrack">
                <div className="miniProgressFill" style={{width: `${phase.completion}%`}} />
              </div>
              <small>{phase.remaining[0] ? `다음: ${phase.remaining[0]}` : "완료"}</small>
            </article>
          ))}
        </div>

        <div className="nextTaskBox">
          <span className="eyebrow">NEXT WORK</span>
          {roadmap.next_tasks.slice(0, 6).map((item, index) => (
            <div key={`${item.phase}:${item.task}`}>
              <b>{index + 1}</b>
              <span><strong>{item.phase}</strong> · {item.task}</span>
            </div>
          ))}
        </div>
      </section>
    </PageShell>
  );
}
