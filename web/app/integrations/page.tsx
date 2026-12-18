import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type IntegrationBoard } from "@/lib/api";
import { koCapability, koStatus } from "@/lib/ko-labels";
import { validateAllIntegrations, validateMarketplace, validateSupplier } from "./actions";

function hasCap(capabilities: string[], ...candidates: string[]) {
  return candidates.some((name) => capabilities.includes(name));
}

function CapabilityMark({ ok }: { ok: boolean }) {
  return <span className={ok ? "capabilityCell capabilityYes" : "capabilityCell capabilityNo"}>{ok ? "✓" : "—"}</span>;
}

function connectionLabel(status: string) {
  if (status === "verified") return "실연결 확인";
  if (status === "failed") return "연결 실패";
  return "미검증";
}

export default async function IntegrationsPage() {
  const data = await commerceGet<IntegrationBoard>("/integrations");
  return (
    <PageShell
      eyebrow="연동 허브 · 실제 API 상태"
      title="연동"
      description="판매채널·도매 공급처·상품 역수집 브리지를 분리하고, 자격증명 설정과 실제 읽기 API 검증 상태를 따로 관리합니다."
    >
      <section className="integrationToolbar panel">
        <div>
          <strong>실제 연결 상태 관리</strong>
          <span>“설정됨”은 키 존재 여부, “실연결 확인”은 외부 API 읽기 호출 성공을 뜻합니다.</span>
        </div>
        <div className="rowActionLinks">
          <form action={validateAllIntegrations}>
            <button className="primaryButton" type="submit">전체 읽기 전용 연결검증</button>
          </form>
          <Link href="/settings">환경설정</Link>
          <Link href="/onboarding">연동 가이드</Link>
          <Link href="/flow">전체 수집</Link>
        </div>
      </section>

      <section className="metricGrid">
        <article className="metricCard">
          <span>판매채널 설정</span>
          <strong>{data.metrics.marketplaces_configured}/{data.metrics.marketplaces}</strong>
          <small>실연결 확인 {data.metrics.marketplaces_verified}/{data.metrics.marketplaces}</small>
        </article>
        <article className="metricCard">
          <span>도매 공급처 설정</span>
          <strong>{data.metrics.suppliers_configured}/{data.metrics.suppliers}</strong>
          <small>실연결 확인 {data.metrics.suppliers_verified}/{data.metrics.suppliers}</small>
        </article>
        <article className="metricCard">
          <span>상품 역수집 브리지</span>
          <strong>{data.metrics.import_bridges}</strong>
          <small>공급처 집계에서 제외</small>
        </article>
      </section>

      <section className="panel accentPanel">
        <span className="eyebrow">집계 기준 정리</span>
        <h2>쿠팡/스마트스토어 “가져오기”는 도매 공급처가 아닙니다</h2>
        <p>
          판매채널에서 기존 상품을 읽어오는 호환 브리지는 별도 표로 분리합니다.
          도매 공급처 숫자는 실제 Supplier Adapter만 계산하므로 더 이상 2/4와 4/4처럼 서로 다른 의미의 숫자가 섞이지 않습니다.
        </p>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead"><h2>판매채널 어댑터</h2><span className="muted">상품·주문·가격·재고·송장</span></div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>채널</th><th>계정</th><th>자격증명</th><th>실연결</th>
                <th>상품등록</th><th>상품수정</th><th>주문수집</th><th>가격</th><th>재고</th><th>송장</th><th>검증</th>
              </tr>
            </thead>
            <tbody>
              {data.marketplaces.map((row) => (
                <tr key={`${row.platform}:${row.account_key}`}>
                  <td><strong>{row.platform}</strong></td>
                  <td>{row.display_name || row.account_key}<small className="cellSub mono">{row.account_key}</small></td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.configured ? "설정됨" : "미설정"}</span></td>
                  <td>
                    <span className={row.connection_status === "verified" ? "statePill" : row.connection_status === "failed" ? "riskPill" : "channelPill"}>
                      {connectionLabel(row.connection_status)}
                    </span>
                    {row.connection_detail ? <small className="cellSub">{row.connection_detail}</small> : null}
                  </td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "products", "product", "listing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "products", "product", "listing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "orders", "order")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "price", "pricing")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "stock", "inventory")} /></td>
                  <td><CapabilityMark ok={hasCap(row.capabilities, "tracking", "shipment")} /></td>
                  <td>
                    <form action={validateMarketplace}>
                      <input type="hidden" name="platform" value={row.platform} />
                      <button className="ghostButton" type="submit" disabled={!row.configured}>읽기 검증</button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><h2>도매 공급처 어댑터</h2><small className="muted">도매꾹 · 도매매 · 온채널 · 오너클랜 · 도매의신</small></div>
          <span className="muted">공식 API 우선 · 쓰기 API는 승인 경계 유지</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>공급처</th><th>자격증명</th><th>실연결</th><th>연동 방식</th><th>지원 API</th><th>검증</th></tr>
            </thead>
            <tbody>
              {data.suppliers.map((row) => (
                <tr key={row.code}>
                  <td><strong>{row.name}</strong><small className="cellSub mono">{row.code}</small></td>
                  <td><span className={row.configured ? "statePill" : "riskPill"}>{row.configured ? "설정됨" : "미설정"}</span></td>
                  <td>
                    <span className={row.connection_status === "verified" ? "statePill" : row.connection_status === "failed" ? "riskPill" : "channelPill"}>
                      {connectionLabel(row.connection_status)}
                    </span>
                    {row.connection_detail ? <small className="cellSub">{row.connection_detail}</small> : null}
                    {row.last_checked_at ? <small className="cellSub mono">{String(row.last_checked_at)}</small> : null}
                  </td>
                  <td>{row.integration_mode}</td>
                  <td>{row.capabilities.map(koCapability).join(" · ") || "—"}</td>
                  <td>
                    <form action={validateSupplier}>
                      <input type="hidden" name="supplier_code" value={row.code} />
                      <button className="ghostButton" type="submit" disabled={!row.configured}>읽기 검증</button>
                    </form>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><h2>판매채널 상품 역수집 브리지</h2><small className="muted">도매 공급처가 아닌 내부 호환 데이터</small></div>
          <span className="muted">{data.imports.length}개</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>브리지</th><th>코드</th><th>용도</th><th>상태</th></tr></thead>
            <tbody>
              {data.imports.map((row) => (
                <tr key={row.code}>
                  <td><strong>{row.name}</strong></td>
                  <td className="mono">{row.code}</td>
                  <td>{row.purpose}</td>
                  <td>{koStatus(row.connection_status || "unknown")}</td>
                </tr>
              ))}
              {!data.imports.length ? <tr><td colSpan={4} className="emptyCell">등록된 역수집 브리지가 없습니다.</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
