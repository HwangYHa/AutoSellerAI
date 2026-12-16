import { PageShell } from "@/components/page-shell";
import { commerceGet, type PricingBoard } from "@/lib/api";
import { PricingWorkspace } from "./pricing-workspace";

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function pct(value: number) {
  return `${(value * 100).toFixed(1)}%`;
}

export default async function PricingPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query = {
    keyword: textParam(params.keyword),
    platform: textParam(params.platform).toLowerCase(),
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
  if (query.platform) api.set("platform", query.platform);
  if (query.risk) api.set("risk", query.risk);

  const data = await commerceGet<PricingBoard>(
    `/pricing?${api.toString()}`,
  );

  const metrics = [
    ["판매 등록", data.metrics.listings, "검색/채널 기준"],
    ["검증 원가", data.metrics.cost_verified, "공급가+배송비 검증"],
    ["역마진", data.metrics.negative_margin, "공헌이익 < 0"],
    ["목표마진 미달", data.metrics.below_target, `목표 ${pct(data.policy.target_margin_rate)}`],
    ["가격 변경안 가능", data.metrics.proposal_eligible, `상승 상한 ${pct(data.policy.max_price_increase_rate)}`],
  ];

  return (
    <PageShell
      eyebrow="가격 · 마진 운영"
      title="가격·마진센터"
      description="검증된 공급가·배송비만 사용해 수익성과 권장가를 계산하고, 판매 등록별 미리보기 후 승인 요청을 생성합니다."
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

      <section className="panel pricingPolicyPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">가격 안전 정책</span>
            <h2>검증 원가 + 승인필수 + 5% 상승 상한</h2>
          </div>
        </div>
        <div className="pricingPolicyGrid">
          <div>
            <span>공급처 원가</span>
            <strong>검증 완료값만 사용</strong>
            <small>공급가와 공급처 배송비가 모두 검증 완료 상태여야 계산</small>
          </div>
          <div>
            <span>판매채널 수수료</span>
            <strong>아직 추정치</strong>
            <small>
              쿠팡 {pct(data.policy.fallback_fee_rate.coupang ?? 0)} · 스마트스토어{" "}
              {pct(data.policy.fallback_fee_rate.smartstore ?? 0)}
            </small>
          </div>
          <div>
            <span>목표 마진</span>
            <strong>{pct(data.policy.target_margin_rate)}</strong>
            <small>목표가격 산출 기준</small>
          </div>
          <div>
            <span>1회 인상 상한</span>
            <strong>최대 {pct(data.policy.max_price_increase_rate)}</strong>
            <small>목표가격이 높아도 한 번의 가격 변경안에는 상한 적용</small>
          </div>
        </div>
      </section>

      <PricingWorkspace
        data={data}
        query={query}
        notice={notice}
        error={error}
      />
    </PageShell>
  );
}
