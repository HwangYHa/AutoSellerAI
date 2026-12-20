import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type Collection, type JobRow, type OrderSyncStatus } from "@/lib/api";
import { koStatus, koTask } from "@/lib/ko-labels";
import { collectRecentOrders, previewSupplierMatches, refreshLinkedSupplierFacts } from "./actions";

type SupplierAutomation = {
  supplier_auto_match?: { enabled: boolean; interval_minutes: number };
  supplier_offer_sync?: { enabled: boolean; interval_minutes: number };
};
function msg(value: string | undefined) { return String(value || "").slice(0, 250); }

export default async function QuickCollectPage({
  searchParams,
}: { searchParams: Promise<{ notice?: string; error?: string }> }) {
  await commerceGet<AuthMe>("/auth/me");
  const params = await searchParams;
  const [o, a, j] = await Promise.allSettled([
    commerceGet<OrderSyncStatus>("/orders/sync/status"),
    commerceGet<SupplierAutomation>("/product-mapping/automation"),
    commerceGet<Collection<JobRow>>("/jobs?limit=30"),
  ] as const);
  const orders = o.status === "fulfilled" ? o.value : null;
  const automation = a.status === "fulfilled" ? a.value : null;
  const jobs = j.status === "fulfilled" ? j.value.items : [];
  return (
    <PageShell eyebrow="판매자센터 · 퀵수집" title="퀵수집"
      description="플레이오토형 원클릭 수집: 안전한 조회만 큐에 예약하고 결과는 통합 작업관리에서 확인합니다.">
      {params.notice ? <div className="noticeBanner">{msg(params.notice)}</div> : null}
      {params.error ? <div className="errorBanner" role="alert">{msg(params.error)}</div> : null}
      {o.status === "rejected" || a.status === "rejected" || j.status === "rejected"
        ? <div className="errorBanner">일부 상태 조회에 실패했습니다. 작업 요청 전 API 및 연동 상태를 확인하세요.</div> : null}
      <section className="panel playautoConsole">
        <div className="panelHead">
          <div><span className="eyebrow">1단계 · 쇼핑몰 선택</span><h2>계정 연결 현황</h2></div>
          <Link className="ghostButton" href="/settings/integrations">API 연결 설정</Link>
        </div>
        <div className="quickChannelCards">
          {["coupang", "smartstore"].map((platform) => (
            <div className="quickChannelCard" key={platform}>
              <strong>{platform === "coupang" ? "쿠팡 Wing" : "네이버 스마트스토어"}</strong>
              <span className={orders?.channels.includes(platform) ? "statePill" : "riskPill"}>
                {orders ? (orders.channels.includes(platform) ? "주문 API 설정됨" : "주문 API 확인 필요") : "확인 불가"}
              </span>
            </div>
          ))}
        </div>
      </section>
      <section className="panel playautoConsole">
        <div className="panelHead"><div><span className="eyebrow">2단계 · 실행 작업 설정</span><h2>안전 퀵수집</h2></div></div>
        <div className="quickCollectGrid">
          <form action={collectRecentOrders} className="quickCollectCard">
            <h3>신규 주문·주문 상태 수집</h3>
            <p>연결된 두 판매채널을 API로 전체 조회합니다. 주문번호 입력 없이 중복을 제거하며, 자동 동기화는 계속 동작합니다.</p>
            <label>조회 기간<select name="hours" defaultValue="168"><option value="24">최근 1일</option><option value="168">최근 7일</option><option value="720">최근 30일</option></select></label>
            <button className="primaryButton" type="submit" disabled={!orders?.channels.length}>주문 동기화</button>
            <small className="muted">자동 주기: {orders?.automatic ? `${orders.interval_minutes}분` : "비활성 또는 확인 불가"}</small>
          </form>
          <form action={previewSupplierMatches} className="quickCollectCard">
            <h3>공급처 미매칭 후보 수집</h3>
            <p>5개 공급처의 상품 정보를 조회하여 동일 상품을 탐색합니다. 이 버튼은 미리보기이므로 연결을 변경하지 않습니다.</p>
            <label>검토할 상품 수<select name="limit" defaultValue="5"><option value="5">5개</option><option value="10">10개</option><option value="25">25개</option></select></label>
            <button className="primaryButton" type="submit">공급처 후보 수집</button>
            <small className="muted">자동 매칭: {automation?.supplier_auto_match?.enabled ? `${automation.supplier_auto_match.interval_minutes}분 주기` : "비활성"}</small>
          </form>
          <form action={refreshLinkedSupplierFacts} className="quickCollectCard">
            <h3>공급가격·재고 정보 갱신</h3>
            <p>연결된 공급처 상품을 다시 조회하고 변경 전후 값을 원장에 기록합니다. 판매채널 가격·발주를 변경하지 않습니다.</p>
            <label>이번 작업 대상<select name="limit" defaultValue="20"><option value="20">20개</option><option value="50">50개</option><option value="100">100개</option></select></label>
            <button className="primaryButton" type="submit">공급정보 동기화</button>
            <small className="muted">정기 동기화: {automation?.supplier_offer_sync?.enabled ? `${automation.supplier_offer_sync.interval_minutes}분 주기` : "비활성"}</small>
          </form>
        </div>
        <p className="muted">모든 요청은 RQ 백그라운드 작업으로 등록됩니다. 승인 없는 실제 발주·상품 등록·채널 가격 변경은 하지 않습니다.</p>
      </section>
      <section className="panel playautoConsole">
        <div className="panelHead"><div><span className="eyebrow">3단계 · 작업 결과</span><h2>최근 수집 작업</h2></div>
          <div className="rowActionLinks"><Link href="/operations">통합 작업관리</Link><Link href="/products/mapping#sync-history">공급처 변경 이력</Link></div>
        </div>
        <div className="tableWrap"><table><thead><tr><th>ID</th><th>작업명</th><th>큐</th><th>상태</th><th>진행률</th></tr></thead><tbody>
          {jobs.filter((row) => ["order_sync", "supplier_auto_match", "supplier_offer_sync", "catalog_sync"].includes(row.task_type)).map((row) =>
            <tr key={row.id}><td>#{row.id}</td><td>{koTask(row.task_type)}</td><td>{row.queue}</td><td>{koStatus(row.status)}</td><td>{row.progress_pct}%</td></tr>)}
          {!jobs.length && <tr><td colSpan={5}>현재 표시할 수집 작업이 없습니다.</td></tr>}
        </tbody></table></div>
      </section>
    </PageShell>
  );
}
