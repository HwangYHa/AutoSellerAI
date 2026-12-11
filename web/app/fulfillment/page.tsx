import { PageShell } from "@/components/page-shell";
import { commerceGet, type FulfillmentBoard } from "@/lib/api";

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
      eyebrow="PROCUREMENT · FULFILLMENT"
      title="발주·배송"
      description="고객 주문 → 공급처 발주 → 송장 → 판매채널 출고 상태를 한 흐름으로 추적합니다."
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

      <section className="panel tablePanel">
        <div className="panelHead">
          <h2>Fulfillment Pipeline</h2>
          <span className="muted">공급처 주문·송장 상태 원장</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>채널</th><th>주문번호</th><th>상품</th><th>판매금액</th>
                <th>공급처</th><th>비용</th><th>발주상태</th><th>송장</th><th>예외</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.order_item_id}>
                  <td>{row.platform}</td>
                  <td className="mono">{row.external_order_id}</td>
                  <td>
                    <strong>{row.product_name}</strong>
                    <small className="cellSub">수량 {row.quantity} · item #{row.order_item_id}</small>
                  </td>
                  <td>₩{won.format(row.sale_amount_krw)}</td>
                  <td>{row.supplier_code || "미선택"}</td>
                  <td>{row.cost_amount_krw ? `₩${won.format(row.cost_amount_krw)}` : "—"}</td>
                  <td><span className="statePill">{row.fulfillment_status || row.item_status}</span></td>
                  <td>
                    {row.tracking_number ? (
                      <>
                        <strong className="mono">{row.tracking_number}</strong>
                        <small className="cellSub">{row.delivery_company || "택배사 미확인"} · {row.invoice_registered ? "채널 반영완료" : "반영 대기"}</small>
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
    </PageShell>
  );
}
