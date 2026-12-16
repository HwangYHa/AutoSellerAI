import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type OperatingFlow } from "@/lib/api";
import { runSafeFlow } from "./actions";

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

const stageHref: Record<string, string> = {
  connections: "/integrations",
  acquire: "/sourcing",
  prepare: "/products",
  listing: "/products",
  orders: "/orders",
  fulfillment: "/fulfillment",
  settlement: "/settlement",
  growth: "/automation",
};

export default async function OperatingFlowPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const notice = textParam(params.notice);
  const error = textParam(params.error);
  const data = await commerceGet<OperatingFlow>("/operating-flow");

  return (
    <PageShell
      eyebrow="원큐 운영 · 8단계 판매 흐름"
      title="판매 운영 전체 프로세스"
      description="연결 → 상품 확보 → 판매 준비 → 채널 등록 → 주문 → 발주·배송 → 정산 → 성장 순서로 현재 상태와 다음 작업을 한 화면에서 확인합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="panel accentPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">안전 자동 실행</span>
            <h2>조회·동기화·이미지 보완만 자동 실행</h2>
          </div>
          <form action={runSafeFlow}>
            <button className="primaryButton" type="submit">안전 작업 실행</button>
          </form>
        </div>
        <p>판매채널 기존상품 읽기와 내부 동기화, 공급처 원본 이미지 보완만 실행합니다. 신규 상품 등록이나 실제 공급처 발주는 실행하지 않습니다.</p>
      </section>

      <section className="metricGrid">
        <article className="metricCard"><span>필수 운영 진행도</span><strong>{Math.round(data.progress * 100)}%</strong><small>{data.completed_required}/{data.required_total} 단계 완료</small></article>
        <article className="metricCard"><span>상품</span><strong>{data.counts.products ?? 0}</strong><small>내부 상품 원장</small></article>
        <article className="metricCard"><span>판매채널 등록</span><strong>{data.counts.listings ?? 0}</strong><small>쿠팡·스마트스토어</small></article>
        <article className="metricCard"><span>주문</span><strong>{data.counts.platform_orders ?? 0}</strong><small>수집 주문</small></article>
        <article className="metricCard"><span>정산</span><strong>{data.counts.financial_orders ?? 0}</strong><small>손익 연결 주문</small></article>
      </section>

      <section className="panel">
        <div className="panelHead">
          <div><span className="eyebrow">8단계 운영 흐름</span><h2>완료 상태와 다음 작업</h2></div>
        </div>
        <div className="flowStageList">
          {data.stages.map((stage) => (
            <article className="flowStageCard" key={stage.key}>
              <div className="flowStageNumber">{String(stage.order).padStart(2, "0")}</div>
              <div className="flowStageBody">
                <div className="flowStageTitle">
                  <strong>{stage.title}</strong>
                  <span className={stage.done ? "statePill" : stage.approval_required ? "riskPill" : "statePill"}>
                    {stage.state}
                  </span>
                </div>
                <p>{stage.description}</p>
                <small>
                  {stage.safe_auto ? "자동화 가능" : ""}
                  {stage.safe_auto && stage.approval_required ? " · " : ""}
                  {stage.approval_required ? "실행 전 승인" : ""}
                  {stage.optional ? " · 선택 단계" : ""}
                </small>
              </div>
              <Link className="ghostButton" href={stageHref[stage.key] ?? "/"}>열기</Link>
            </article>
          ))}
        </div>
      </section>

      <section className="panel">
        <span className="eyebrow">다음 한 가지</span>
        {data.next_stage ? (
          <div className="nextStageBox">
            <div>
              <h2>{String(data.next_stage.order).padStart(2, "0")}. {data.next_stage.title}</h2>
              <p>{data.next_stage.description}</p>
              {data.next_stage.approval_required ? (
                <small className="dangerText">외부 상태 또는 비용이 바뀌는 단계이므로 승인 후 실행합니다.</small>
              ) : null}
            </div>
            <Link className="primaryButton" href={stageHref[data.next_stage.key] ?? "/"}>다음 작업 열기</Link>
          </div>
        ) : (
          <div className="noticeBanner">필수 운영 단계가 완료 상태입니다.</div>
        )}
      </section>
    </PageShell>
  );
}
