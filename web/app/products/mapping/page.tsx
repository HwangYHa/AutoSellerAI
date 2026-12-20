import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type SupplierMappingBoard } from "@/lib/api";
import { requestSupplierAutoMatch, saveSupplierAutomation } from "./actions";
import { SupplierOpsPanels, type SupplierLiveAudit, type SupplierSyncHistory } from "@/components/supplier-ops-panels";

type SupplierMatchReviewQueue = { count: number;
  items: Array<{ product_id: number; name: string; status: string; reason: string; job_id: number }>;
};

type SupplierMatchLatest = {
  task_id: number | null; status: string; error?: string;
  scanned: number; linked: number; review: number; failed: number;
  next_cursor?: number; dry_run?: boolean;
  items: Array<{ product_id: number; name: string; status: string;
    supplier_code: string; supplier_product_id: string; landed_cost_krw: number | null;
    candidates: number; reasons: string[] }>;
};

type MappingAutomation = Record<"supplier_auto_match" | "supplier_offer_sync", {
  enabled: boolean; interval_minutes: number; last_enqueued_at: string | null;
}>;

const won = new Intl.NumberFormat("ko-KR");

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function mappingUrl(query: {
  keyword: string;
  status: string;
  offset: number;
  limit: number;
}, patch: Partial<{ keyword: string; status: string; offset: number; limit: number }>) {
  const merged = { ...query, ...patch };
  const params = new URLSearchParams();
  if (merged.keyword) params.set("keyword", merged.keyword);
  if (merged.status) params.set("status", merged.status);
  if (merged.offset > 0) params.set("offset", String(merged.offset));
  if (merged.limit !== 100) params.set("limit", String(merged.limit));
  const value = params.toString();
  return value ? `/products/mapping?${value}` : "/products/mapping";
}

const statusMeta: Record<string, { label: string; className: string }> = {
  READY: { label: "발주 준비 완료", className: "statePill" },
  NEEDS_VERIFICATION: { label: "검증 필요", className: "riskPill" },
  NEEDS_SUPPLIER_MAPPING: { label: "공급처 매핑 필요", className: "riskPill" },
  NO_OFFER: { label: "오퍼 없음", className: "riskPill" },
  NOT_REQUIRED: { label: "공급처 불필요", className: "statePill" },
};

export default async function ProductMappingPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const query = {
    keyword: textParam(params.keyword),
    status: textParam(params.status).toUpperCase(),
    offset: Math.max(0, numberParam(params.offset, 0)),
    limit: Math.max(25, Math.min(200, numberParam(params.limit, 100))),
  };

  const api = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.keyword) api.set("keyword", query.keyword);
  if (query.status) api.set("status", query.status);

  const [data, automation, latest, reviewQueue] = await Promise.all([
    commerceGet<SupplierMappingBoard>(`/product-mapping?${api.toString()}`),
    commerceGet<MappingAutomation>("/product-mapping/automation"),
    commerceGet<SupplierMatchLatest>("/product-mapping/auto-match/latest"),
    commerceGet<SupplierMatchReviewQueue>("/product-mapping/review-queue"),
  ]);
  const [audit, history] = await Promise.all([
    commerceGet<SupplierLiveAudit>("/product-mapping/live-audit").catch(() => null),
    commerceGet<SupplierSyncHistory>("/product-mapping/sync-history?limit=20").catch(() => null),
  ]);
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const tabs = [
    ["", "전체"],
    ["NEEDS_SUPPLIER_MAPPING", "공급처 매핑 필요"],
    ["NEEDS_VERIFICATION", "검증 필요"],
    ["READY", "발주 준비 완료"],
    ["NOT_REQUIRED", "공급처 불필요"],
    ["NO_OFFER", "오퍼 없음"],
  ];

  return (
    <PageShell
      eyebrow="상품 데이터 · 공급처 매핑"
      title="상품 매핑센터"
      description="판매채널에서 가져온 상품을 실제 도매 공급상품과 분리해 보고, 공급가·재고·MOQ·옵션 검증 상태를 기준으로 자동발주 가능 여부를 판단합니다."
    >
      <div className="rowActionLinks">
        <Link className="primaryButton" href="/sku-matching">SKU 매칭 워크벤치</Link>
        <Link className="ghostButton" href="/quick-collect">퀵수집</Link>
        <Link className="ghostButton" href="/operations">통합 작업관리</Link>
      </div>
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div role="alert" className="errorBanner">{error}</div> : null}
      <section className="panel batchMatchPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">공급처 통합 매칭 · 5개 API</span>
            <h2>미연결 상품 자동 탐색</h2>
          </div>
          <Link className="ghostButton" href="/help">사용 방법</Link>
        </div>
        <p>온채널 · 오너클랜 · 도매의 신 · 도매매 · 도매꾹. 실제 API 인증된 공급처만 조회합니다. 동일 상품의 코드·옵션·규격·가격·배송비·재고·MOQ가 확인된 경우에만 자동 연결되며, 나머지는 검토 대상입니다.</p>
        <form className="batchMatchActions" action={requestSupplierAutoMatch}>
          <label>한 번에 탐색할 상품
            <select name="limit" defaultValue="10">
              <option value="5">5개</option>
              <option value="10">10개</option>
              <option value="25">25개</option>
            </select>
          </label>
          <label>시작 상품 ID (0 = 자동 이어가기)
            <input name="start_after" type="number" min="0" defaultValue="0" />
          </label>
          <button type="submit" name="dry_run" value="1" className="ghostButton">미리보기 탐색</button>
          <button type="submit" name="dry_run" value="0" className="primaryButton">검증된 상품만 자동 연결</button>
          <Link className="ghostButton" href="/operations">실행 결과·오류 로그</Link>
        </form>
        <p>서버 작업 큐에서 순차 처리됩니다. 미리보기는 DB를 변경하지 않습니다. 동일 상품 증거가 부족하면 자동 연결되지 않습니다.</p>
      </section>

      <section className="panel batchMatchPanel">
        <div className="panelHead"><h2>주기적 공급처 자동화</h2><span className="muted">스케줄러 설정</span></div>
        <form className="batchMatchActions" action={saveSupplierAutomation}>
          <label>미연결 자동 탐색
            <select name="auto_match_enabled" defaultValue={automation.supplier_auto_match?.enabled ? "1" : "0"}>
              <option value="0">해제</option><option value="1">사용</option>
            </select>
          </label>
          <label>탐색 주기 (분)
            <input type="number" name="auto_match_interval_minutes" min="30" max="1440" defaultValue={automation.supplier_auto_match?.interval_minutes ?? 180} />
          </label>
          <label>연결 공급처 정보 갱신
            <select name="supplier_refresh_enabled" defaultValue={automation.supplier_offer_sync?.enabled ? "1" : "0"}>
              <option value="0">해제</option><option value="1">사용</option>
            </select>
          </label>
          <label>갱신 주기 (분)
            <input type="number" name="supplier_refresh_interval_minutes" min="30" max="1440" defaultValue={automation.supplier_offer_sync?.interval_minutes ?? 360} />
          </label>
          <button type="submit" className="primaryButton">스케줄 저장</button>
        </form>
        <p>공급정보 자동 갱신을 처음 활성화하려면 운영 PC에서 실데이터 확인과 공급처 API 샘플 검증을 통과해야 합니다. 통과 후 발급된 24시간 유효한 로컬 검증 기록이 없으면 화면 활성화가 차단됩니다. 외부 판매채널 가격·재고 변경 및 실제 발주는 실행되지 않습니다.</p>
      </section>

      <section className="panel batchMatchPanel">
        <div className="panelHead">
          <div><span className="eyebrow">자동 매칭 결과</span><h2>최신 작업 · 검토 대상</h2></div>
          <span className="muted">작업 #{latest.task_id ?? "—"} · {latest.status} · 다음 커서 {latest.next_cursor ?? 0}</span>
        </div>
        <div className="batchMatchStats">
          <span>조회 <strong>{latest.scanned}</strong></span>
          <span>자동 연결 <strong>{latest.linked}</strong></span>
          <span>검토 <strong>{latest.review}</strong></span>
          <span>오류 <strong>{latest.failed}</strong></span>
        </div>
        {latest.error ? <div role="alert" className="errorBanner">{latest.error}</div> : null}
        {latest.items.length ? (
          <div className="tableWrap">
            <table>
              <thead><tr><th>상품</th><th>판정</th><th>후보</th><th>공급처/합계 원가</th><th>검토 사유</th><th>작업</th></tr></thead>
              <tbody>
                {latest.items.map((item) => (
                  <tr key={item.product_id}>
                    <td><strong>{item.name}</strong><small className="cellSub mono">#{item.product_id}</small></td>
                    <td><span className={["EXACT", "LINKED"].includes(item.status) ? "statePill" : "riskPill"}>{item.status}</span></td>
                    <td>{item.candidates}</td>
                    <td>{item.supplier_code || "—"}<small className="cellSub">{item.landed_cost_krw === null ? "원가 미확인" : `₩${won.format(item.landed_cost_krw)}`}</small></td>
                    <td>{item.reasons?.join(", ") || "—"}</td>
                    <td><Link className="ghostButton" href={`/products/mapping/${item.product_id}`}>상세 검토</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p>실행한 작업의 완료 결과가 여기에 표시됩니다. 작업 등록 직후에는 운영 로그에서 진행 상태를 확인하세요.</p>}
      </section>

      <SupplierOpsPanels audit={audit} history={history} />
      <section className="panel batchMatchPanel" id="reviews">
        <div className="panelHead">
          <div><span className="eyebrow">검토함 · 최근 작업 기록</span><h2>불확실하거나 실패한 공급처 후보</h2></div>
          <span className="muted">{reviewQueue.count}개</span>
        </div>
        <p>자동 연결되지 않은 항목입니다. 해당 상품의 공급처 상세로 이동해 옵션과 공급정보를 직접 확인하세요. 이 목록은 최근 100개 완료 작업 기록을 기준으로 구성됩니다.</p>
        {reviewQueue.items.length ? (
          <div className="tableWrap">
            <table>
              <thead><tr><th>상품</th><th>상태</th><th>검토 사유</th><th>기록</th><th>작업</th></tr></thead>
              <tbody>
                {reviewQueue.items.map((row) => (
                  <tr key={row.product_id}>
                    <td><strong>{row.name}</strong><small className="cellSub mono">#{row.product_id}</small></td>
                    <td><span className="riskPill">{row.status}</span></td>
                    <td>{row.reason}</td><td className="mono">#{row.job_id}</td>
                    <td><Link href={`/products/mapping/${row.product_id}`} className="ghostButton">수동 검토</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p>현재 최근 작업 기록에 남아 있는 검토 대상이 없습니다.</p>}
      </section>
      <section className="metricGrid mappingMetricGrid">
        <div className="metricCard">
          <span>전체 상품</span>
          <strong>{won.format(data.metrics.products)}</strong>
          <small>현재 검색 기준 통합 상품</small>
        </div>
        <div className="metricCard">
          <span>공급처 매핑 필요</span>
          <strong>{won.format(data.metrics.needs_supplier_mapping)}</strong>
          <small>판매채널 가져오기 정보만 존재</small>
        </div>
        <div className="metricCard">
          <span>검증 필요</span>
          <strong>{won.format(data.metrics.needs_verification)}</strong>
          <small>실제 공급처는 있으나 발주 조건 미검증</small>
        </div>
        <div className="metricCard">
          <span>발주 준비 완료</span>
          <strong>{won.format(data.metrics.ready)}</strong>
          <small>가격·배송비·재고·MOQ·옵션 검증 완료</small>
        </div>
        <div className="metricCard">
          <span>공급처 불필요</span>
          <strong>{won.format(data.metrics.not_required)}</strong>
          <small>자체재고·주문제작·OEM·수동 이행</small>
        </div>
        <div className="metricCard">
          <span>오퍼 없음</span>
          <strong>{won.format(data.metrics.no_offer)}</strong>
          <small>위탁 상품인데 공급상품 연결 자체가 없음</small>
        </div>
      </section>

      <section className="workspaceToolbar panel">
        <form className="workspaceSearch mappingSearch" action="/products/mapping" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="keyword"
              defaultValue={query.keyword}
              placeholder="SKU · 상품명 · 브랜드 검색"
            />
          </div>
          <input type="hidden" name="status" value={query.status} />
          <input type="hidden" name="limit" value={query.limit} />
          <button className="primaryButton" type="submit">검색</button>
          <Link className="ghostButton" href="/products/mapping">초기화</Link>
        </form>

        <div className="statusTabs" aria-label="상품 매핑 상태 필터">
          {tabs.map(([value, label]) => (
            <Link
              key={value || "all"}
              className={`statusTab ${query.status === value ? "statusTabActive" : ""}`}
              href={mappingUrl(query, { status: value, offset: 0 })}
            >
              {label}
            </Link>
          ))}
        </div>
      </section>

      <section className="panel tablePanel mappingWorkspaceTable">
        <div className="panelHead">
          <div>
            <span className="eyebrow">공급처 연계 및 검증</span>
            <h2>공급상품 연결 상태</h2>
          </div>
          <div className="tableHeadMeta">
            <span>검색 결과 {won.format(data.count)}건</span>
            <span>현재 페이지 {data.items.length}건</span>
          </div>
        </div>

        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>SKU / 상품</th>
                <th>판매채널</th>
                <th>현재 공급 계보</th>
                <th>실제 공급처</th>
                <th>공급가</th>
                <th>재고</th>
                <th>검증</th>
                <th>문제</th>
                <th>작업</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => {
                const meta = statusMeta[row.mapping_status] ?? {
                  label: row.mapping_status,
                  className: "riskPill",
                };
                return (
                  <tr key={row.product_id}>
                    <td className="productIdentityCell">
                      <strong>{row.product_name}</strong>
                      <small className="cellSub mono">{row.sku}</small>
                      <small className="cellSub">이행 {row.fulfillment_mode}</small>
                      <small className="cellSub">
                        {row.brand || "브랜드 미지정"} · {row.category || "카테고리 미지정"}
                      </small>
                    </td>
                    <td>
                      <div className="channelPills">
                        {row.channels.length
                          ? row.channels.map((channel) => (
                              <span className="channelPill" key={channel}>{channel}</span>
                            ))
                          : <span className="muted">미등록</span>}
                      </div>
                    </td>
                    <td>
                      {row.placeholder_suppliers.length ? (
                        <>
                          <strong>{row.placeholder_suppliers.join(", ")}</strong>
                          <small className="cellSub">판매채널 가져오기 정보 · 발주 공급처 아님</small>
                        </>
                      ) : (
                        <span className="muted">없음</span>
                      )}
                    </td>
                    <td>
                      {row.mapping_status === "NOT_REQUIRED" ? (
                        <span className="muted">공급처 발주 미사용</span>
                      ) : row.real_suppliers.length ? (
                        <>
                          <strong>{row.real_suppliers.join(", ")}</strong>
                          <small className="cellSub">{row.real_offer_count}개 실제 오퍼</small>
                        </>
                      ) : (
                        <span className="dangerText">미연결</span>
                      )}
                    </td>
                    <td>
                      {row.best_supply_price_krw
                        ? `₩${won.format(row.best_supply_price_krw)}`
                        : "—"}
                    </td>
                    <td>
                      {row.stock_qty === null ? "미확인" : won.format(row.stock_qty)}
                    </td>
                    <td>
                      <span className={meta.className}>{meta.label}</span>
                      <small className="cellSub">
                        {row.mapping_status === "NOT_REQUIRED"
                          ? "내부 이행 프로필 사용"
                          : `준비된 오퍼 ${row.verified_ready_offer_count}`}
                      </small>
                    </td>
                    <td className="mappingIssuesCell">
                      {row.issues.length
                        ? row.issues.map((issue) => (
                            <small className="cellSub dangerText" key={issue}>{issue}</small>
                          ))
                        : <span className="muted">문제 없음</span>}
                    </td>
                    <td>
                      {row.mapping_status === "NOT_REQUIRED" ? (
                        <Link
                          className="ghostButton compactButton"
                          href={`/products?selected=${row.product_id}`}
                        >
                          이행 프로필
                        </Link>
                      ) : (
                        <Link
                          className="primaryButton compactButton"
                          href={`/products/mapping/${row.product_id}`}
                        >
                          공급처 찾기
                        </Link>
                      )}
                    </td>
                  </tr>
                );
              })}
              {!data.items.length ? (
                <tr>
                  <td className="emptyCell" colSpan={9}>조건에 맞는 상품이 없습니다.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>

        <div className="tablePager">
          <Link
            className={`ghostButton ${query.offset <= 0 ? "disabledButton" : ""}`}
            aria-disabled={query.offset <= 0}
            href={mappingUrl(query, { offset: Math.max(0, query.offset - query.limit) })}
          >
            ← 이전
          </Link>
          <span>
            {data.count ? query.offset + 1 : 0}–{query.offset + data.items.length} / {won.format(data.count)}
          </span>
          <Link
            className={`ghostButton ${query.offset + data.items.length >= data.count ? "disabledButton" : ""}`}
            aria-disabled={query.offset + data.items.length >= data.count}
            href={mappingUrl(query, { offset: query.offset + query.limit })}
          >
            다음 →
          </Link>
        </div>
      </section>

      <section className="panel mappingSafetyPanel">
        <span className="eyebrow">안전 게이트</span>
        <h2>판매채널에서 가져온 상품은 자동발주 공급처로 간주하지 않습니다.</h2>
        <p>
          쿠팡·스마트스토어에서 역수집한 상품 정보에는 실제 도매 공급가·배송비·재고·MOQ가 없을 수 있습니다.
          MercantOS는 해당 값을 임의로 만들어 발주하지 않고, 위탁 상품은 실제 공급처 오퍼와 검증 정보가 준비된 경우에만 자동발주 후보로 승격합니다.
          비위탁 상품은 SupplierOffer 대신 상품센터의 이행 프로필 원가·재고 Truth를 사용합니다.
        </p>
      </section>
    </PageShell>
  );
}
