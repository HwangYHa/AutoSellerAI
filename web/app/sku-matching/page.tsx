import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type SupplierCandidateSearch, type SupplierMappingBoard } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");
const statuses = [
  ["NEEDS_SUPPLIER_MAPPING", "미연결"], ["NEEDS_VERIFICATION", "검증 대기"],
  ["READY", "연결 완료"], ["", "전체"],
];
function raw(value: string | string[] | undefined, max = 100) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim().slice(0, max);
}
function number(value: string, fallback = 0) { const n = Number(value); return Number.isInteger(n) && n >= 0 ? n : fallback; }

export default async function SkuMatchingPage({
  searchParams,
}: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  await commerceGet<AuthMe>("/auth/me");
  const params = await searchParams;
  const status = raw(params.status) || "NEEDS_SUPPLIER_MAPPING";
  const keyword = raw(params.keyword);
  const supplier = raw(params.supplier, 30);
  const offset = number(raw(params.offset), 0);
  const search = raw(params.search) === "1";
  const api = new URLSearchParams({ limit: "50", offset: String(offset) });
  if (status !== "ALL") api.set("status", status);
  if (keyword) api.set("keyword", keyword);
  const board = await commerceGet<SupplierMappingBoard>("/product-mapping?" + api.toString());
  const selected = number(raw(params.selected), 0);
  const row = board.items.find((item) => item.product_id === selected) ?? board.items[0];
  let candidates: SupplierCandidateSearch | null = null;
  let candidateError = "";
  if (search && row) {
    try {
      const query = new URLSearchParams({ keyword: row.product_name, limit: "30" });
      if (supplier) query.set("supplier", supplier);
      candidates = await commerceGet<SupplierCandidateSearch>(
        `/product-mapping/${row.product_id}/candidates?${query.toString()}`);
    } catch {
      candidateError = "공급처 후보 API 조회에 실패했습니다. 공급처 인증과 서버 작업 로그를 확인하세요.";
    }
  }
  const makeUrl = (pid?: number, nextStatus = status) => {
    const q = new URLSearchParams({ status: nextStatus, offset: "0" });
    if (keyword) q.set("keyword", keyword);
    if (pid) q.set("selected", String(pid));
    return "/sku-matching?" + q.toString();
  };
  return (
    <PageShell eyebrow="상품 · SKU 자동 매칭" title="SKU 매칭 워크벤치"
      description="PlayAuto 방식의 좌측 미연결 상품·우측 공급처 후보 비교. 검증 전 자동 발주 또는 강제 연결을 허용하지 않습니다.">
      <div className="rowActionLinks"><Link href="/products/mapping" className="ghostButton">전체 매핑센터</Link>
        <Link href="/quick-collect" className="ghostButton">퀵수집</Link>
        <Link href="/settings/integrations" className="ghostButton">API 연결 설정</Link></div>
      <section className="panel playautoConsole">
        <div className="skuWorkbench">
          <div className="skuPane skuMasterPane">
            <div className="panelHead"><h2>① 판매상품 선택</h2><span className="muted">{board.count}개 검색 결과</span></div>
            <nav className="statusTabs skuTabs" aria-label="SKU 상태 분류">
              {statuses.map(([value, label]) =>
                <Link key={label} className={status === value ? "statusTab statusTabActive" : "statusTab"}
                  href={makeUrl(undefined, value || "ALL")}>{label}</Link>)}
            </nav>
            <form className="workspaceSearch skuSearch" action="/sku-matching" method="get">
              <input type="hidden" name="status" value={status} />
              <input name="keyword" defaultValue={keyword} placeholder="상품명 · SKU 검색" />
              <button className="primaryButton" type="submit">검색</button>
            </form>
            <div className="skuRows">
              {board.items.map((item) => (
                <Link key={item.product_id}
                  className={row?.product_id === item.product_id ? "skuRow skuRowSelected" : "skuRow"}
                  href={makeUrl(item.product_id)}>
                  <strong>{item.product_name}</strong>
                  <small>{item.sku} · #{item.product_id}</small>
                  <span className={item.mapping_status === "READY" ? "statePill" : "riskPill"}>
                    {item.mapping_status === "READY" ? "매칭 완료" : item.mapping_status === "NEEDS_VERIFICATION" ? "검증 필요" : "공급처 미연결"}
                  </span>
                </Link>
              ))}
              {!board.items.length ? <p className="muted">조회된 상품이 없습니다.</p> : null}
            </div>
            <nav className="rowActionLinks" aria-label="검색 페이지">
              {offset > 0 ? <Link href={`/sku-matching?status=${encodeURIComponent(status)}&offset=${Math.max(0,offset-50)}`}>이전 50개</Link> : null}
              {offset + board.items.length < board.count ? <Link href={`/sku-matching?status=${encodeURIComponent(status)}&offset=${offset+50}`}>다음 50개</Link> : null}
            </nav>
          </div>
          <div className="skuPane skuSupplierPane">
            <div className="panelHead"><h2>② 공급처 후보 비교</h2><span className="muted">정확한 식별자·옵션·MOQ 검증</span></div>
            {row ? <>
              <div className="skuSelected"><strong>{row.product_name}</strong>
                <small>SKU {row.sku} · 현재 공급처: {row.real_suppliers.join(", ") || "미연결"}</small>
                <p className="muted">원산지·규격·색상·사이즈·옵션이 일치해야 해. 이미지나 상품명 유사도만으로는 자동 연결하지 않아.</p>
              </div>
              <form className="batchMatchActions" action="/sku-matching" method="get">
                <input type="hidden" name="status" value={status} />
                <input type="hidden" name="keyword" value={keyword} />
                <input type="hidden" name="selected" value={row.product_id} />
                <input type="hidden" name="search" value="1" />
                <label>공급처<select name="supplier" defaultValue={supplier}>
                  <option value="">전체 5개 공급처</option>
                  <option value="onchannel">온채널</option><option value="ownerclan">오너클랜</option>
                  <option value="domesin">도매의 신</option><option value="domemai">도매매</option>
                  <option value="domeggook">도매꾹</option>
                </select></label>
                <button className="primaryButton" type="submit">후보 조회</button>
              </form>
              {candidateError ? <div className="errorBanner">{candidateError}</div> : null}
              {candidates ? <>
                <p className="muted">조회 후보 {candidates.count}건 · 연결은 상세 검토 화면에서만 진행합니다.</p>
                <div className="tableWrap skuCandidateTable"><table><thead>
                  <tr><th>공급처 상품</th><th>공급가</th><th>배송비</th><th>재고</th><th>MOQ</th><th>증거</th><th>조치</th></tr>
                </thead><tbody>
                  {candidates.items.map((item) => (
                    <tr key={item.supplier_code + ":" + item.supplier_product_id}>
                      <td><strong>{item.name}</strong><small className="cellSub">{item.supplier_code} · {item.supplier_product_id}</small></td>
                      <td>{item.evidence.price_known ? won.format(item.supply_price_krw) + "원" : "미확인"}</td>
                      <td>{item.evidence.shipping_fee_known && item.shipping_fee_krw !== null ? won.format(item.shipping_fee_krw) + "원" : "미확인"}</td>
                      <td>{item.evidence.stock_known ? item.stock_qty : "미확인"}</td>
                      <td><span className={item.moq === 1 ? "statePill" : "riskPill"}>{item.moq ?? "미확인"}</span></td>
                      <td>{item.evidence.variant_identity_verified ? "옵션 식별됨" : "옵션 검토"}</td>
                      <td><Link className="ghostButton" href={`/products/mapping/${row.product_id}?supplier=${encodeURIComponent(item.supplier_code)}&search=1`}>상세 검토</Link></td>
                    </tr>
                  ))}
                  {!candidates.items.length ? <tr><td colSpan={7}>후보가 없습니다. 공급처 API 인증 또는 검색 키워드를 확인하세요.</td></tr> : null}
                </tbody></table></div>
              </> : <p className="muted">상품을 선택하고 '후보 조회'를 누르면 실제 공급처 API를 조회합니다. 선택 전에는 자동 API 요청을 하지 않습니다.</p>}
            </> : <p className="muted">좌측에서 검토할 상품을 선택하세요.</p>}
          </div>
        </div>
      </section>
    </PageShell>
  );
}
