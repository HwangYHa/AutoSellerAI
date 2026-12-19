import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type IntegrationBoard } from "@/lib/api";
import { koCapability, koStatus } from "@/lib/ko-labels";
import { checkSupplierApi, syncLinkedSuppliers } from "./actions";

function hasCap(capabilities: string[], ...candidates: string[]) {
  return candidates.some((name) => capabilities.includes(name));
}

function CapabilityMark({ ok }: { ok: boolean }) {
  return <span className={ok ? "capabilityCell capabilityYes" : "capabilityCell capabilityNo"}>{ok ? "✓" : "—"}</span>;
}

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string; error?: string }>;
}) {
  const { notice, error } = await searchParams;
  const data = await commerceGet<IntegrationBoard>("/integrations");
  return (
    <PageShell
      eyebrow="연동 허브"
      title="연동"
      description="판매채널과 공급처 계정을 표준 어댑터로 연결하고, 자격증명 원문을 노출하지 않은 채 연동 상태를 관리합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div role="alert" className="errorBanner">{error}</div> : null}
      <section className="integrationToolbar panel">
        <div>
          <strong>쇼핑몰 계정 관리</strong>
          <span>판매채널 계정과 지원 기능을 한 화면에서 확인합니다.</span>
        </div>
        <div className="rowActionLinks">
          <Link href="/settings">환경설정</Link>
          <Link href="/onboarding">연동 가이드</Link>
          <Link href="/flow">전체 수집</Link>
        </div>
      </section>

      <section className="metricGrid">
        <article className="metricCard"><span>판매채널</span><strong>{data.metrics.marketplaces_configured}/{data.metrics.marketplaces}</strong><small>설정 완료</small></article>
        <article className="metricCard"><span>공급처</span><strong>{data.metrics.suppliers_configured}/{data.metrics.suppliers}</strong><small>설정 완료</small></article>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead"><h2>판매채널 어댑터</h2><span className="muted">상품·주문·가격·재고·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>채널</th><th>계정</th><th>연동 상태</th><th>상품등록</th><th>상품수정</th><th>주문수집</th><th>가격</th><th>재고</th><th>송장</th><th>연결 방식</th></tr></thead>
            <tbody>
              {data.marketplaces.map((row) => (
                <tr key={`${row.platform}:${row.account_key}`}>
                  <td><strong>{row.platform}</strong></td>
                  <td>{row.display_name || row.account_key}<small className="cellSub mono">{row.account_key}</small></td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{koStatus(row.status)}</span></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "products", "product", "listing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "products", "product", "listing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "orders", "order")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "price", "pricing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "stock", "inventory")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "tracking", "shipment")} /></td>
                  <td>{row.source === "runtime" ? "런타임" : row.source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <h2>공급처 어댑터</h2>
          <form action={syncLinkedSuppliers}>
            <button className="ghostButton" type="submit">연결 상품 정보 갱신</button>
          </form>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>공급처</th><th>계정</th><th>연동 상태</th><th>연결 상태</th><th>지원 기능</th><th>API 확인</th></tr></thead>
            <tbody>
              {data.suppliers.map((row) => (
                <tr key={`${row.code}:${row.account_key}`}>
                  <td><strong>{row.name}</strong><small className="cellSub mono">{row.code}</small></td>
                  <td>{row.account_key}</td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.configured ? "설정됨" : "미설정"}</span></td>
                  <td>{row.connection_status ? koStatus(row.connection_status) : "연결 정보 없음"}</td>
                  <td>{row.capabilities.map(koCapability).join(" · ") || "—"}</td>
                  <td>{row.configured && ["domeggook", "domemai", "onchannel", "ownerclan", "domesin"].includes(row.code) ? (
                    <form action={checkSupplierApi}>
                      <input type="hidden" name="supplier" value={row.code} />
                      <button className="ghostButton" type="submit">API 조회 테스트</button>
                    </form>
                  ) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
