import { PageShell } from "@/components/page-shell";
import { commerceGet, type InventoryBoard } from "@/lib/api";
import { InventoryWorkspace } from "./inventory-workspace";

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export default async function InventoryPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query = {
    keyword: textParam(params.keyword),
    risk: textParam(params.risk).toUpperCase(),
    offset: Math.max(0, numberParam(params.offset, 0)),
    limit: Math.max(25, Math.min(200, numberParam(params.limit, 100))),
  };
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const api = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.keyword) api.set("keyword", query.keyword);
  if (query.risk) api.set("risk", query.risk);

  const data = await commerceGet<InventoryBoard>(
    `/inventory?${api.toString()}`,
  );

  const metrics = [
    ["통합 상품", data.metrics.products, "검색/상태 기준"],
    ["검증 재고", data.metrics.stock_verified, "실제 공급처 known=true"],
    ["재고 미확인", data.metrics.unknown_stock, "미검증 또는 Offer 없음"],
    ["저재고", data.metrics.low_stock, "안전+예약 기준 이하"],
    ["Proposal 가능", data.metrics.proposal_eligible, "승인 전 외부변경 0건"],
  ];

  return (
    <PageShell
      eyebrow="INVENTORY · STOCK OPERATIONS"
      title="재고센터"
      description="검증된 공급처 재고만 사용해 품절·복구 위험을 판단하고, 안전재고 정책과 승인형 재고변경을 운영합니다."
    >
      <section className="metricGrid">
        {metrics.map(([label, value, note]) => (
          <article className="metricCard" key={String(label)}>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>{note}</small>
          </article>
        ))}
      </section>

      <section className="panel inventorySafetyPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">INVENTORY SAFETY POLICY</span>
            <h2>검증 재고만 사용 · STALE 차단 · 승인필수</h2>
          </div>
        </div>
        <div className="inventorySafetyGrid">
          <div>
            <span>Supplier Stock</span>
            <strong>검증 완료값만 사용</strong>
            <small>OSOfferVerification.stock_known=true인 실제 공급처 Offer만 관측재고로 인정</small>
          </div>
          <div>
            <span>Freshness</span>
            <strong>{data.freshness_hours}시간</strong>
            <small>기준을 넘긴 재고는 STALE로 분류하고 자동 변경 근거에서 제외</small>
          </div>
          <div>
            <span>Marketplace Mutation</span>
            <strong>Approval 필수</strong>
            <small>자동화도 직접 변경하지 않고 Proposal → Approval → Outbox → Worker 경로 사용</small>
          </div>
          <div>
            <span>Multi-option Restore</span>
            <strong>근거 없으면 차단</strong>
            <small>옵션별 재고 매핑 없이 총재고를 임의 분배하지 않음</small>
          </div>
        </div>
      </section>

      <InventoryWorkspace
        data={data}
        query={query}
        notice={notice}
        error={error}
      />
    </PageShell>
  );
}
