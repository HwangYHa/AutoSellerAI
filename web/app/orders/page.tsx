import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type Collection,
  type OrderDetail,
  type OrderRow,
  type OrderSyncStatus,
} from "@/lib/api";
import { OrderWorkspace } from "./order-workspace";
import { koStatus } from "@/lib/ko-labels";

const won = new Intl.NumberFormat("ko-KR");

function numberParam(value: string | string[] | undefined, fallback = 0) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? fallback);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function orderUrl(query: {
  keyword: string;
  status: string;
  platform: string;
  offset: number;
  limit: number;
}) {
  const params = new URLSearchParams();
  if (query.keyword) params.set("keyword", query.keyword);
  if (query.status) params.set("status", query.status);
  if (query.platform) params.set("platform", query.platform);
  if (query.offset > 0) params.set("offset", String(query.offset));
  if (query.limit !== 100) params.set("limit", String(query.limit));
  const value = params.toString();
  return value ? `/orders?${value}` : "/orders";
}

export default async function OrdersPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const selected = Math.max(0, numberParam(params.selected, 0));
  const query = {
    keyword: textParam(params.keyword),
    status: textParam(params.status),
    platform: textParam(params.platform).toLowerCase(),
    offset: Math.max(0, numberParam(params.offset, 0)),
    limit: Math.max(25, Math.min(200, numberParam(params.limit, 100))),
  };
  const notice = textParam(params.notice);
  const error = textParam(params.error);

  const apiParams = new URLSearchParams({
    limit: String(query.limit),
    offset: String(query.offset),
  });
  if (query.keyword) apiParams.set("keyword", query.keyword);
  if (query.status) apiParams.set("status", query.status);
  if (query.platform) apiParams.set("platform", query.platform);

  const [data, sync] = await Promise.all([
    commerceGet<Collection<OrderRow>>(`/orders?${apiParams.toString()}`),
    commerceGet<OrderSyncStatus>("/orders/sync/status"),
  ]);
  const detail = selected
    ? await commerceGet<OrderDetail>(`/orders/${selected}`)
    : null;
  const closeHref = orderUrl(query);

  return (
    <PageShell
      eyebrow="주문 관리 · 주문 운영"
      title="주문센터"
      description="판매채널 주문을 검색·상태별 분류하고, SKU·발주·송장·클레임 예외를 대량 운영합니다."
    >
      <OrderWorkspace
        items={data.items}
        query={query}
        sync={sync}
        notice={notice}
        error={error}
      />

      {detail ? (
        <>
          <Link href={closeHref} className="drawerBackdrop" aria-label="주문 상세 닫기" />
          <aside className="detailDrawer wideDrawer">
            <div className="drawerHead">
              <div>
                <span className="eyebrow">주문 상세</span>
                <h2>{detail.order.platform} · {detail.order.external_order_id}</h2>
                <small>{new Date(detail.order.ordered_at).toLocaleString("ko-KR")}</small>
              </div>
              <Link href={closeHref} className="drawerClose" aria-label="닫기">×</Link>
            </div>

            <div className="detailFacts">
              <div><span>상태</span><strong>{koStatus(detail.order.status)}</strong></div>
              <div><span>수취인</span><strong>{detail.order.receiver_name || "—"}</strong></div>
              <div><span>연락처</span><strong>{detail.order.receiver_phone || "—"}</strong></div>
              <div><span>계정</span><strong>{detail.order.account_key}</strong></div>
            </div>

            <div className="addressBox">
              <span>배송지</span>
              <strong>{detail.order.shipping_address || "—"}</strong>
              <small>{detail.order.shipping_message || "배송메모 없음"}</small>
            </div>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>연결된 운영 화면</h3><span>주문 #{detail.order.id}</span></div>
              <div className="linkedWorkspaceGrid">
                <Link className="ghostButton" href="/fulfillment">발주·배송</Link>
                <Link className="ghostButton" href={`/settlement?keyword=${encodeURIComponent(detail.order.external_order_id)}`}>정산·실순이익</Link>
                <Link className="ghostButton" href="/approvals">승인 작업함</Link>
                <Link className="ghostButton" href="/operations">운영 관제</Link>
              </div>
              <small className="muted">같은 주문번호를 기준으로 발주·송장·손익 데이터를 이어서 확인합니다.</small>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>주문 품목</h3><span>{detail.items.length}</span></div>
              <div className="drawerList">
                {detail.items.map((row) => (
                  <article key={row.id} className="drawerStackItem">
                    <div className="drawerItemTop">
                      <div>
                        <strong>{row.product_name}</strong>
                        <small className="mono">{row.external_item_id}</small>
                      </div>
                      <span className={!row.mapping_ready || row.exception_code || row.claim_blocked ? "riskPill" : "statePill"}>
                        {row.mapping_ready ? koStatus(row.status) : "매핑 확인"}
                      </span>
                    </div>

                    <div className="drawerMetaGrid">
                      <span>수량 <b>{row.quantity}</b></span>
                      <span>판매 <b>₩{won.format(row.amount_krw)}</b></span>
                      <span>매핑 <b>{row.mapping_score}/100</b></span>
                      <span>보류 <b>{row.shipment_hold ? "예" : "아니요"}</b></span>
                      <span>클레임 <b>{row.claim_blocked ? "차단" : "—"}</b></span>
                    </div>

                    {!row.mapping_ready ? (
                      <div className="drawerSubCard">
                        <span>자동매핑 확인 필요</span>
                        <strong>신뢰도 {row.mapping_score}/100</strong>
                        <small>
                          {row.mapping_issues.length ? row.mapping_issues.join(" · ") : (row.exception_code || "연결 정보 확인 필요")}
                        </small>
                      </div>
                    ) : null}

                    {row.fulfillment ? (
                      <div className="drawerSubCard">
                        <span>발주·배송</span>
                        <strong>{row.fulfillment.supplier_code || "공급처 미지정"} · {koStatus(row.fulfillment.status)}</strong>
                        <small>
                          {row.fulfillment.tracking_number
                            ? `${row.fulfillment.delivery_company || "택배"} ${row.fulfillment.tracking_number}`
                            : "송장 대기"}
                        </small>
                      </div>
                    ) : null}

                    {row.settlement ? (
                      <div className="drawerSubCard">
                        <span>실손익</span>
                        <strong className={row.settlement.net_profit_krw < 0 ? "dangerText" : ""}>
                          ₩{won.format(row.settlement.net_profit_krw)}
                        </strong>
                        <small>
                          매출 ₩{won.format(row.settlement.gross_revenue_krw)} ·
                          비용 ₩{won.format(row.settlement.total_cost_krw)}
                        </small>
                      </div>
                    ) : null}

                    <div className="rowActionLinks">
                      {row.product_id ? <Link href={`/products?selected=${row.product_id}`}>상품 보기</Link> : null}
                      {row.product_id ? <Link href={`/seo?product_id=${row.product_id}`}>SEO 진단</Link> : null}
                      <Link href={`/settlement?keyword=${encodeURIComponent(row.external_item_id || detail.order.external_order_id)}`}>손익 보기</Link>
                    </div>
                    {row.hold_reason ? <small className="dangerText">{row.hold_reason}</small> : null}
                  </article>
                ))}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>클레임</h3><span>{detail.claims.length}</span></div>
              <div className="drawerList compact">
                {detail.claims.length ? detail.claims.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.claim_type} · {koStatus(row.status)}</strong>
                      <small>{row.reason || "사유 없음"} · 원본 상태 {row.raw_status || "—"}</small>
                    </div>
                    <span className={["requested", "approved", "processing"].includes(row.status) ? "riskPill" : "statePill"}>
                      {koStatus(row.status)}
                    </span>
                  </article>
                )) : <p className="muted">클레임이 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>상태 변경 이력</h3><span>{detail.transitions.length}</span></div>
              <div className="timelineList">
                {detail.transitions.length ? detail.transitions.map((row) => (
                  <div key={row.id}>
                    <span className="timelineDot" />
                    <div>
                      <strong>{row.entity_type} · {koStatus(row.from_state)} → {koStatus(row.to_state)}</strong>
                      <small>{row.reason || "상태 변경"} · {row.actor}</small>
                    </div>
                  </div>
                )) : <p className="muted">상태이력이 없습니다.</p>}
              </div>
            </section>
          </aside>
        </>
      ) : null}
    </PageShell>
  );
}
