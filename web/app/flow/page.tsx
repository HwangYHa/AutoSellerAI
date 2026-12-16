import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet } from "@/lib/api";
import { runSafeOneClick } from "./actions";

type ProcessStatus = {
  progress: number;
  completed_required: number;
  required_total: number;
  connections: {
    ready: boolean;
    sales_ready?: boolean;
    supplier_ready?: boolean;
    checks?: Record<string, boolean>;
  };
  counts: Record<string, number>;
  stages: Array<{
    order: number;
    key: string;
    title: string;
    description: string;
    optional: boolean;
    safe_auto: boolean;
    approval_required: boolean;
    done: boolean;
    state: string;
  }>;
  next_stage: null | {
    order: number;
    key: string;
    title: string;
    description: string;
    approval_required: boolean;
  };
};

const routeMap: Record<string, string> = {
  connections: "/integrations",
  acquire: "/sourcing",
  prepare: "/products",
  listing: "/approvals",
  orders: "/orders",
  fulfillment: "/fulfillment",
  settlement: "/settlement",
  growth: "/ai",
};

const stageHints: Record<string, string[]> = {
  connections: ["판매채널", "공급처", "AI"],
  acquire: ["상품 소싱", "기존상품 동기화", "공급처 매핑"],
  prepare: ["상품 정보", "가격", "재고", "이미지·SEO"],
  listing: ["승인 작업함", "판매채널 등록"],
  orders: ["주문 수집", "클레임"],
  fulfillment: ["발주", "송장", "배송"],
  settlement: ["정산", "실순이익"],
  growth: ["AI 운영", "콘텐츠·캠페인"],
};

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

export default async function FlowPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const notice = textParam(params.notice);
  const error = textParam(params.error);
  const status = await commerceGet<ProcessStatus>("/operations/process-status");
  const progress = Math.round(status.progress * 100);

  return (
    <PageShell
      eyebrow="원큐 운영 · 연결형 업무 흐름"
      title="판매 운영 전체 프로세스"
      description="8501의 원큐 운영 UX를 3000으로 옮겨, 연결 → 소싱 → 판매 준비 → 등록 → 주문 → 발주·배송 → 정산 → 성장 데이터를 한 흐름으로 연결합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="flowHero panel">
        <div className="flowHeroHead">
          <div>
            <span className="eyebrow">운영 진행도</span>
            <h2>{status.completed_required}/{status.required_total} 필수 단계 완료</h2>
            <p>이미 완료된 단계는 반복하지 않고, 다음 필요한 업무로 바로 이동합니다.</p>
          </div>
          <strong>{progress}%</strong>
        </div>
        <div className="progressTrack"><div className="progressFill" style={{ width: progress + "%" }} /></div>
        <div className="flowMetrics">
          <div><span>상품</span><strong>{status.counts.products || 0}</strong></div>
          <div><span>판매채널 등록</span><strong>{status.counts.listings || 0}</strong></div>
          <div><span>주문</span><strong>{status.counts.platform_orders || 0}</strong></div>
          <div><span>정산</span><strong>{status.counts.financial_orders || 0}</strong></div>
        </div>
      </section>

      <section className="panel safeOneClick">
        <div>
          <span className="eyebrow">안전 자동 실행</span>
          <h2>읽기·동기화 작업만 한 번에 실행</h2>
          <p>판매채널 기존상품 동기화와 공급처 이미지 보완만 실행합니다. 실제 상품 등록이나 공급처 발주는 실행하지 않습니다.</p>
        </div>
        <form action={runSafeOneClick}>
          <input type="hidden" name="sync_marketplaces" value="true" />
          <input type="hidden" name="refresh_images" value="true" />
          <button className="primaryButton" type="submit">▶ 안전 작업 실행</button>
        </form>
      </section>

      <section className="flowStageGrid">
        {status.stages.map((stage) => (
          <article className={"panel flowStageCard " + (stage.done ? "flowStageDone" : "")} key={stage.key}>
            <div className="flowStageNumber">{String(stage.order).padStart(2, "0")}</div>
            <div className="flowStageBody">
              <div className="flowStageTitle">
                <h3>{stage.title}</h3>
                <span className={stage.done ? "statePill" : stage.approval_required ? "riskPill" : "neutralPill"}>
                  {stage.state}
                </span>
              </div>
              <p>{stage.description}</p>
              <div className="flowStageTags">
                {(stageHints[stage.key] || []).map((tag) => <span key={tag}>{tag}</span>)}
                {stage.safe_auto ? <span>자동화 가능</span> : null}
                {stage.approval_required ? <span>실행 전 승인</span> : null}
              </div>
            </div>
            <Link className="ghostButton" href={routeMap[stage.key] || "/"}>화면 열기 →</Link>
          </article>
        ))}
      </section>

      <section className="twoCol flowRelationSection">
        <article className="panel">
          <span className="eyebrow">다음 한 가지</span>
          {status.next_stage ? (
            <>
              <h2>{String(status.next_stage.order).padStart(2, "0")}. {status.next_stage.title}</h2>
              <p>{status.next_stage.description}</p>
              {status.next_stage.approval_required ? (
                <div className="warningBanner">외부 상태나 비용이 바뀌는 단계입니다. 승인 작업함에서 대상과 값을 확인한 뒤 실행합니다.</div>
              ) : null}
              <Link className="primaryButton linkButton" href={routeMap[status.next_stage.key] || "/"}>다음 작업으로 이동</Link>
            </>
          ) : (
            <>
              <h2>필수 운영 단계 완료</h2>
              <p>이제 상품·주문·수익을 운영하면서 소싱과 성장 데이터를 반복 학습하면 됩니다.</p>
            </>
          )}
        </article>

        <article className="panel">
          <span className="eyebrow">데이터 관계</span>
          <h2>한 상품을 중심으로 연결되는 화면</h2>
          <div className="relationshipPipeline">
            <Link href="/sourcing">소싱</Link><i>→</i>
            <Link href="/products">통합 상품</Link><i>→</i>
            <Link href="/products/mapping">공급처 매핑</Link><i>→</i>
            <Link href="/pricing">가격</Link><i>→</i>
            <Link href="/inventory">재고</Link><i>→</i>
            <Link href="/orders">주문</Link><i>→</i>
            <Link href="/settlement">실순이익</Link>
          </div>
          <p className="muted">상품 ID·SKU·Listing·Order Item 관계를 기준으로 같은 데이터를 다른 업무 화면에서 이어서 확인합니다.</p>
        </article>
      </section>
    </PageShell>
  );
}
