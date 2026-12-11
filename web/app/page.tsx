import { PageShell } from "@/components/page-shell";
import { commerceGet, type Overview } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

export default async function OverviewPage() {
  const data = await commerceGet<Overview>("/overview");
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
    </PageShell>
  );
}
