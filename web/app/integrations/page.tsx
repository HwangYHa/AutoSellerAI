import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type IntegrationBoard, type IntegrationSettings } from "@/lib/api";
import { koCapability, koStatus } from "@/lib/ko-labels";
import { checkMarketplaceApi, checkSupplierApi, saveIntegrationSettings, syncLinkedSuppliers } from "./actions";

function hasCap(capabilities: string[], ...candidates: string[]) {
  return candidates.some((name) => capabilities.includes(name));
}

function CapabilityMark({ ok }: { ok: boolean }) {
  return <span className={ok ? "capabilityCell capabilityYes" : "capabilityCell capabilityNo"}>{ok ? "✓" : "—"}</span>;
}

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ notice?: string; error?: string; profile?: string }>;
}) {
  const { notice, error, profile } = await searchParams;
  const me = await commerceGet<AuthMe>("/auth/me");
  let dataError = "";
  let data: IntegrationBoard;
  try {
    data = await commerceGet<IntegrationBoard>("/integrations");
  } catch {
    dataError = "연동 현황 조회 API가 응답하지 않습니다. 연결 설정의 저장 여부와 무관하게 API·작업 로그를 확인하세요.";
    data = { metrics: { marketplaces: 0, marketplaces_configured: 0, suppliers: 0,
      suppliers_configured: 0 }, marketplaces: [], suppliers: [] };
  }
  let settings: IntegrationSettings | null = null;
  let settingsError = "";
  if (me.tenant_id === 1 && ["admin", "owner"].includes(me.role)) {
    try {
      settings = await commerceGet<IntegrationSettings>("/integrations/settings");
    } catch {
      settingsError = "연동 설정 API 조회 실패. 관리자 권한 및 Seller API 버전을 확인하세요.";
    }
  }
  return (
    <PageShell
      eyebrow="연동 허브"
      title="API 연결 설정"
      description="판매채널과 공급처 계정을 표준 어댑터로 연결하고, 자격증명 원문을 노출하지 않은 채 연동 상태를 관리합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div role="alert" className="errorBanner">{error}</div> : null}
      {settingsError ? <div role="alert" className="errorBanner">{settingsError}</div> : null}
      {dataError ? <div role="alert" className="errorBanner">{dataError}</div> : null}
      <section className="integrationToolbar panel">
        <div>
          <strong>쇼핑몰 계정 관리</strong>
          <span>판매채널 계정과 지원 기능을 한 화면에서 확인합니다.</span>
        </div>
        <div className="rowActionLinks">
          <Link href="/settings">환경설정</Link>
          <Link href="/help">사용 가이드</Link>
          <Link href="/onboarding">연동 가이드</Link>
          <Link href="/flow">전체 수집</Link>
        </div>
      </section>

      {settings ? (
        <section className="settingsSection" id="api-settings">
          <h2>API 연결 설정</h2>
          <p className="muted">변경할 값만 입력하고 저장하세요. 기존 설정은 입력란을 비워두면 유지됩니다.</p>
          {!settings.can_save ? <p className="errorBanner">연동 설정 저장에는 설치 단계에서 생성하는 데이터 암호화 키가 필요합니다.</p> : null}
          <div className="settingsRows">
            {settings.profiles.map((row) => (
              <details className="settingsRow" key={row.code} open={profile === row.code || (!profile && row.code === "coupang")}>
                <summary>
                  <span>{row.name}</span>
                  <strong>{row.fields.filter((field) => field.configured).length}/{row.fields.length}개 설정</strong>
                  <i>⌄</i>
                </summary>
                <div className="settingsRowBody">
                  <form action={saveIntegrationSettings} key={`${row.code}:${notice || error || ""}`} autoComplete="off">
                    <input type="hidden" name="code" value={row.code} />
                    <div className="connectionFields">
                      {row.fields.map((field) => (
                        <label key={field.key}>
                          <span>{field.label}</span>
                          <input
                            name={`setting.${field.key}`}
                            type={/key|secret|password|_pw$|token/.test(field.key) ? "password" : "text"}
                            autoComplete="new-password"
                            spellCheck={false}
                            placeholder={field.saved ? "화면에서 저장됨" : field.configured ? "기존 설정 있음" : ""}
                            maxLength={4096}
                          />
                        </label>
                      ))}
                    </div>
                    <button className="primaryButton" type="submit" disabled={!settings.can_save}>연동 설정 저장</button>
                  </form>
                  {["coupang", "smartstore"].includes(row.code) ? (
                    <form action={checkMarketplaceApi}>
                      <input type="hidden" name="code" value={row.code} />
                      <button className="ghostButton" type="submit">저장된 주문 API 테스트</button>
                    </form>
                  ) : null}
                </div>
              </details>
            ))}
          </div>
        </section>
      ) : null}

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
