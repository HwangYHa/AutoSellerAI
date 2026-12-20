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
      <nav className="operatorDashboardActions" aria-label="주요 업무 바로가기">
        <Link href="/orders"><span className="operatorDashboardIcon">01</span><span><strong>주문 수집·관리</strong><small>쿠팡 · 스마트스토어 주문</small></span><span aria-hidden="true">›</span></Link>
        <Link href="/sku-matching"><span className="operatorDashboardIcon">02</span><span><strong>공급처 SKU 매칭</strong><small>미연결 상품 · 검증 대기</small></span><span aria-hidden="true">›</span></Link>
        <Link href="/quick-collect"><span className="operatorDashboardIcon">03</span><span><strong>퀵수집</strong><small>주문·공급정보 일괄 수집</small></span><span aria-hidden="true">›</span></Link>
        <Link href="/operations"><span className="operatorDashboardIcon">04</span><span><strong>작업관리</strong><small>실패·진행·승인 확인</small></span><span aria-hidden="true">›</span></Link>
      </nav>
      <section className="operatorProcessFlow panel" aria-label="판매 운영 흐름">
        <div className="panelHead"><div><span className="eyebrow">실무 흐름 안내</span><h2>주문부터 정산까지</h2></div>
          <Link className="ghostButton" href="/help">사용 가이드</Link></div>
        <div className="operatorProcessSteps">
          <Link href="/quick-collect"><span>01</span><strong>주문 수집</strong><small>채널 API</small></Link>
          <Link href="/sku-matching"><span>02</span><strong>상품 매칭</strong><small>공급처 검증</small></Link>
          <Link href="/fulfillment"><span>03</span><strong>발주·배송</strong><small>승인 및 송장</small></Link>
          <Link href="/inventory"><span>04</span><strong>재고 관리</strong><small>변경 이력</small></Link>
          <Link href="/settlement"><span>05</span><strong>정산·수익</strong><small>추정 / 확정</small></Link>
        </div>
      </section>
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
          <h2>MercantOS Core</h2>
          <p>
            PostgreSQL → 트랜잭션 아웃박스 → 디스패처 → 도메인 큐 → 워커 →
            판매채널/공급처 어댑터 순서로 작업을 처리합니다.
          </p>
          <div className="pipeline">
            <span>DB</span><i>→</i><span>Outbox</span><i>→</i><span>Queue</span><i>→</i><span>Worker</span>
          </div>
        </article>
      </section>

      <section className="panel workspaceHub" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">운영 도구 허브</span>
            <h2>상품·콘텐츠 운영</h2>
          </div>
          <Link className="ghostButton" href="/flow">원큐 운영 보기</Link>
        </div>
        <div className="roadmapGrid">
          {[
            ["🔎", "상품 소싱", "수요·검색량·공급처 후보를 비교하고 상품으로 가져옵니다.", "/sourcing"],
            ["📈", "SEO 최적화", "쿠팡·스마트스토어 실상품 정보를 읽어 개선 우선순위를 진단합니다.", "/seo"],
            ["💰", "가격·재고", "검증 원가와 공급처 재고를 기준으로 가격·품절 위험을 관리합니다.", "/pricing"],
            ["🖼️", "AI 이미지 스튜디오", "Stable Diffusion 이미지 생성과 체형 프리셋을 운영합니다.", "/image-studio"],
            ["🚀", "상품 성장 허브", "상세자산·Threads·추적링크·캠페인·수익 데이터를 연결합니다.", "/growth"],
            ["🧵", "Threads 운영센터", "댓글·구매의도·예약 게시·주문 귀속을 관리합니다.", "/threads"],
            ["🛒", "주문·발주·정산", "주문에서 공급처 발주·송장·정산·실순이익까지 이어서 봅니다.", "/orders"],
            ["🤖", "AI 운영 에이전트", "운영 이상을 분석하고 승인 가능한 작업 제안을 생성합니다.", "/ai"],
          ].map(([icon, title, desc, href]) => (
            <Link className="roadmapPhase workspaceHubCard" href={href} key={href}>
              <div className="roadmapPhaseHead"><strong>{icon} {title}</strong><span>→</span></div>
              <small>{desc}</small>
            </Link>
          ))}
        </div>
      </section>

      <section className="panel roadmapPanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">개발 진행률</span>
            <h2>MercantOS 개발 진행률</h2>
          </div>
          <strong className="roadmapPercent">{roadmap.overall_percent.toFixed(1)}%</strong>
        </div>
        <div className="progressTrack" aria-label="MercantOS 개발 진행률">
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
