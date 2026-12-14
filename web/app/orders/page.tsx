import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type Collection,
  type OrderDetail,
  type OrderRow,
} from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

function selectedId(value: string | string[] | undefined) {
  const raw = Array.isArray(value) ? value[0] : value;
  const parsed = Number(raw ?? 0);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

export default async function OrdersPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const selected = selectedId(params.selected);
  const data = await commerceGet<Collection<OrderRow>>("/orders?limit=200");
  const detail = selected
    ? await commerceGet<OrderDetail>(`/orders/${selected}`)
    : null;

  return (
    <PageShell
      eyebrow="OMS · ORDER FLOW"
      title="주문"
      description="판매채널 주문부터 SKU 매칭·발주·송장·배송·클레임까지 한 흐름으로 추적합니다."
    >
      <section className="panel tablePanel">
        <div className="panelHead">
          <h2>최근 주문 {data.count}건</h2>
          <span className="muted">행을 눌러 주문 원장 상세 보기</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>채널</th><th>주문번호</th><th>수취인</th><th>상품수</th><th>금액</th><th>예외</th><th>상태</th></tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.id} className={selected === row.id ? "selectedRow" : ""}>
                  <td>{row.platform}</td>
                  <td className="mono">
                    <Link className="rowLink" href={`/orders?selected=${row.id}`}>
                      {row.external_order_id}
                    </Link>
                  </td>
                  <td>
                    <Link className="rowLink" href={`/orders?selected=${row.id}`}>
                      {row.receiver_name || "—"}
                    </Link>
                  </td>
                  <td>{row.item_count}</td>
                  <td>₩{won.format(row.amount_krw)}</td>
                  <td className={row.exception_count ? "dangerText" : ""}>{row.exception_count}</td>
                  <td><span className="statePill">{row.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {detail ? (
        <>
          <Link href="/orders" className="drawerBackdrop" aria-label="주문 상세 닫기" />
          <aside className="detailDrawer wideDrawer">
            <div className="drawerHead">
              <div>
                <span className="eyebrow">ORDER DETAIL</span>
                <h2>{detail.order.platform} · {detail.order.external_order_id}</h2>
                <small>{new Date(detail.order.ordered_at).toLocaleString("ko-KR")}</small>
              </div>
              <Link href="/orders" className="drawerClose" aria-label="닫기">×</Link>
            </div>

            <div className="detailFacts">
              <div><span>상태</span><strong>{detail.order.status}</strong></div>
              <div><span>수취인</span><strong>{detail.order.receiver_name || "—"}</strong></div>
              <div><span>연락처</span><strong>{detail.order.receiver_phone || "—"}</strong></div>
              <div><span>Account</span><strong>{detail.order.account_key}</strong></div>
            </div>
            <div className="addressBox">
              <span>배송지</span>
              <strong>{detail.order.shipping_address || "—"}</strong>
              <small>{detail.order.shipping_message || "배송메모 없음"}</small>
            </div>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>Order Items</h3><span>{detail.items.length}</span></div>
              <div className="drawerList">
                {detail.items.map((row) => (
                  <article key={row.id} className="drawerStackItem">
                    <div className="drawerItemTop">
                      <div>
                        <strong>{row.product_name}</strong>
                        <small className="mono">{row.external_item_id}</small>
                      </div>
                      <span className={row.exception_code || row.claim_blocked ? "riskPill" : "statePill"}>
                        {row.status}
                      </span>
                    </div>
                    <div className="drawerMetaGrid">
                      <span>수량 <b>{row.quantity}</b></span>
                      <span>판매 <b>₩{won.format(row.amount_krw)}</b></span>
                      <span>보류 <b>{row.shipment_hold ? "YES" : "NO"}</b></span>
                      <span>Claim <b>{row.claim_blocked ? "BLOCKED" : "—"}</b></span>
                    </div>
                    {row.fulfillment ? (
                      <div className="drawerSubCard">
                        <span>Fulfillment</span>
                        <strong>{row.fulfillment.supplier_code || "공급처 미지정"} · {row.fulfillment.status}</strong>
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
                        <small>매출 ₩{won.format(row.settlement.gross_revenue_krw)} · 비용 ₩{won.format(row.settlement.total_cost_krw)}</small>
                      </div>
                    ) : null}
                    {row.hold_reason ? <small className="dangerText">{row.hold_reason}</small> : null}
                  </article>
                ))}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>Claims</h3><span>{detail.claims.length}</span></div>
              <div className="drawerList compact">
                {detail.claims.length ? detail.claims.map((row) => (
                  <article key={row.id}>
                    <div>
                      <strong>{row.claim_type} · {row.status}</strong>
                      <small>{row.reason || "사유 없음"} · source {row.raw_status || "—"}</small>
                    </div>
                    <span className={["requested", "approved", "processing"].includes(row.status) ? "riskPill" : "statePill"}>
                      {row.status}
                    </span>
                  </article>
                )) : <p className="muted">클레임이 없습니다.</p>}
              </div>
            </section>

            <section className="drawerSection">
              <div className="drawerSectionHead"><h3>State History</h3><span>{detail.transitions.length}</span></div>
              <div className="timelineList">
                {detail.transitions.length ? detail.transitions.map((row) => (
                  <div key={row.id}>
                    <span className="timelineDot" />
                    <div>
                      <strong>{row.entity_type} · {row.from_state} → {row.to_state}</strong>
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
