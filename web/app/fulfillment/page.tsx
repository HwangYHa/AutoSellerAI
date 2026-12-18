import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type FulfillmentBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import {
  bulkHoldShipment,
  bulkReleaseShipment,
  prepareFulfillment,
  registerInternalTracking,
} from "./actions";

const won = new Intl.NumberFormat("ko-KR");

export default async function FulfillmentPage() {
  const data = await commerceGet<FulfillmentBoard>("/fulfillment?limit=300");
  const metrics = [
    ["승인 대기", data.metrics.approval_wait],
    ["발주 처리중", data.metrics.ordering],
    ["공급처 주문완료", data.metrics.ordered],
    ["송장 대기", data.metrics.tracking_wait],
    ["채널 송장완료", data.metrics.shipped],
    ["예외", data.metrics.exceptions],
  ];

  return (
    <PageShell
      eyebrow="발주 · 배송 운영"
      title="발주·배송"
      description="고객 주문 → 공급처/내부 이행 → 송장 → 판매채널 출고 상태를 한 흐름으로 추적합니다."
    >
      <section className="metricGrid">
        {metrics.map(([label, value]) => (
          <article className="metricCard" key={String(label)}>
            <span>{label}</span>
            <strong>{value}</strong>
            <small>최근 {data.metrics.total}개 주문 품목 기준</small>
          </article>
        ))}
      </section>

      <form action={bulkHoldShipment}>
        <section className="bulkBar panel">
          <div className="bulkHint">
            <strong>일괄 배송 보류 관리</strong>
            <span>선택한 주문품목의 내부 배송 보류만 변경합니다. 판매채널 API는 호출하지 않습니다.</span>
            <small>활성 클레임이 걸린 품목은 일괄 “보류 해제”로 풀 수 없습니다.</small>
          </div>
          <input
            className="bulkReason"
            name="reason"
            placeholder="보류 사유 (예: 주소 확인, 고객 요청)"
            maxLength={500}
          />
          <div className="bulkActions">
            <button className="dangerButton" type="submit">선택 보류</button>
            <button className="ghostButton" type="submit" formAction={bulkReleaseShipment}>선택 보류 해제</button>
          </div>
        </section>

        <section className="panel tablePanel">
          <div className="panelHead">
            <h2>발주·배송 처리 현황</h2>
            <span className="muted">공급처 주문·송장 상태 원장 · 최대 300건 일괄 선택</span>
          </div>
          <div className="tableWrap">
            <table>
              <thead>
                <tr>
                  <th className="checkCell">선택</th>
                  <th>채널</th><th>주문번호</th><th>상품</th><th>판매금액</th>
                  <th>이행</th><th>공급처</th><th>비용</th><th>이행상태</th><th>송장</th><th>예외</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((row) => (
                  <tr key={row.order_item_id}>
                    <td className="checkCell">
                      <input
                        className="rowCheckbox"
                        type="checkbox"
                        name="order_item_ids"
                        value={row.order_item_id}
                        aria-label={`주문품목 ${row.order_item_id} 선택`}
                      />
                    </td>
                    <td>{row.platform}</td>
                    <td>
                      <Link className="rowLink mono" href={`/orders?selected=${row.order_id}`}>
                        {row.external_order_id}
                      </Link>
                      <small className="cellSub"><Link href={`/settlement?keyword=${encodeURIComponent(row.external_order_id)}`}>정산 보기</Link></small>
                    </td>
                    <td>
                      <strong>{row.product_name}</strong>
                      <small className="cellSub">수량 {row.quantity} · item #{row.order_item_id}</small>
                    </td>
                    <td>₩{won.format(row.sale_amount_krw)}</td>
                    <td><span className="statePill">{row.fulfillment_mode}</span></td>
                    <td>{row.fulfillment_mode === "dropship" ? (row.supplier_code || "미선택") : "내부 이행"}</td>
                    <td>
                      {row.supply_cost_known && row.shipping_cost_known
                        ? `₩${won.format(row.cost_amount_krw)}`
                        : "미확인"}
                    </td>
                    <td><span className="statePill">{koStatus(row.fulfillment_status || row.item_status)}</span></td>
                    <td>
                      {row.tracking_number ? (
                        <>
                          <strong className="mono">{row.tracking_number}</strong>
                          <small className="cellSub">
                            {row.delivery_company || "택배사 미확인"} · {row.invoice_registered ? "채널 반영완료" : "반영 대기"}
                          </small>
                        </>
                      ) : "—"}
                    </td>
                    <td className={row.error ? "dangerText" : ""}>{row.error || "정상"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </form>

      <section className="panel tablePanel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div>
            <span className="eyebrow">비위탁 출고 작업</span>
            <h2>자체재고 · 주문제작 · OEM · 수동 이행</h2>
          </div>
          <span className="muted">판매채널 송장 반영은 Approval → Outbox → dangerous worker</span>
        </div>
        <div className="drawerList">
          {data.items
            .filter((row) => row.fulfillment_mode !== "dropship" && !row.invoice_registered)
            .map((row) => (
              <article key={row.order_item_id} className="drawerStackItem">
                <div className="drawerItemTop">
                  <div>
                    <strong>{row.product_name}</strong>
                    <small>
                      {row.fulfillment_mode} · 주문 {row.external_order_id} · 수량 {row.quantity}
                    </small>
                  </div>
                  <span className="statePill">{koStatus(row.fulfillment_status || row.item_status)}</span>
                </div>
                {!row.fulfillment_id ? (
                  <form action={prepareFulfillment}>
                    <input type="hidden" name="order_item_id" value={row.order_item_id} />
                    <button className="primaryButton" type="submit">내부 이행 준비</button>
                  </form>
                ) : row.tracking_number ? (
                  <div className="drawerSubCard">
                    <span>송장 채널 반영 대기</span>
                    <strong>{row.delivery_company} · {row.tracking_number}</strong>
                    <small>승인/아웃박스/위험작업 큐 상태는 승인 작업함과 운영 관제에서 확인합니다.</small>
                  </div>
                ) : (
                  <form action={registerInternalTracking} className="drawerMetaGrid">
                    <input type="hidden" name="fulfillment_id" value={row.fulfillment_id} />
                    <label>
                      택배사
                      <input name="delivery_company" required placeholder="예: CJ대한통운" maxLength={80} />
                    </label>
                    <label>
                      송장번호
                      <input name="tracking_number" required placeholder="송장번호" maxLength={140} />
                    </label>
                    <button className="primaryButton" type="submit">송장 등록 요청</button>
                  </form>
                )}
              </article>
            ))}
          {!data.items.some((row) => row.fulfillment_mode !== "dropship" && !row.invoice_registered) ? (
            <p className="muted">현재 처리할 비위탁 출고 작업이 없습니다.</p>
          ) : null}
        </div>
      </section>
    </PageShell>
  );
}
