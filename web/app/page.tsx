import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type Overview, type RoadmapBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

export default async function OverviewPage() {
  const [data, roadmap] = await Promise.all([
    commerceGet<Overview>("/overview"),
    commerceGet<RoadmapBoard>("/roadmap"),
  ]);
  const metrics = [
    ["통합 상품", won.format(data.metrics.products), "현재 운영 상품"],
    ["판매 상품", won.format(data.metrics.active_listings), "쿠팡·스마트스토어"],
    ["처리 중 주문", won.format(data.metrics.open_orders), "완료·취소 제외"],
    ["누적 매출", `₩${won.format(data.metrics.revenue_krw)}`, "정산 원장 기준"],
    ["순이익", `₩${won.format(data.metrics.profit_krw)}`, "비용 반영"],
  ];

  return (
    <PageShell
      eyebrow="상거래 운영 관제센터"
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

      <section className="panel commerceJourneyPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">연결형 운영 흐름</span>
            <h2>소싱부터 실순이익까지 한 상품 흐름으로 이동</h2>
          </div>
          <Link className="ghostButton" href="/flow">전체 흐름 보기 →</Link>
        </div>
        <div className="relationshipPipeline overviewJourney">
          <Link href="/sourcing">상품 소싱</Link><i>→</i>
          <Link href="/products">통합 상품</Link><i>→</i>
          <Link href="/products/mapping">공급처 매핑</Link><i>→</i>
          <Link href="/pricing">가격</Link><i>→</i>
          <Link href="/inventory">재고</Link><i>→</i>
          <Link href="/orders">주문</Link><i>→</i>
          <Link href="/fulfillment">발주·배송</Link><i>→</i>
          <Link href="/settlement">정산·수익</Link>
        </div>
      </section>

      <section className="twoCol">
        <article className="panel">
          <div className="panelHead">
            <div>
              <span className="eyebrow">지금 처리할 일</span>
              <h2>지금 처리할 일</h2>
            </div>
          </div>
          <div className="attentionList">
            <div><span>승인 대기</span><strong>{data.attention.pending_approvals}</strong></div>
            <div><span>실패 작업</span><strong>{data.attention.failed_tasks}</strong></div>
            <div><span>전송 대기 명령</span><strong>{data.attention.pending_outbox}</strong></div>
          </div>
        </article>

        <article className="panel accentPanel">
          <span className="eyebrow">자동화 구성</span>
          <h2>Commerce OS v4</h2>
          <p>
            PostgreSQL → 트랜잭션 아웃박스 → 디스패처 → 도메인 큐 → 워커 →
            판매채널/공급처 어댑터 순서로 작업을 처리합니다.
          </p>
          <div className="pipeline">
            <span>DB</span><i>→</i><span>Outbox</span><i>→</i><span>Queue</span><i>→</i><span>Worker</span>
          </div>
        </article>
      </section>

      <section className="panel roadmapPanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">개발 진행률</span>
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
          <span className="eyebrow">다음 작업</span>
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
