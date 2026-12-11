import { PageShell } from "@/components/page-shell";
import { commerceGet, type Collection, type OrderRow } from "@/lib/api";

const won = new Intl.NumberFormat("ko-KR");

export default async function OrdersPage() {
  const data = await commerceGet<Collection<OrderRow>>("/orders?limit=200");
  return (
    <PageShell
      eyebrow="OMS · ORDER FLOW"
      title="주문"
      description="판매채널 주문부터 SKU 매칭·발주·송장·배송까지 한 흐름으로 추적합니다."
    >
      <section className="panel tablePanel">
        <div className="panelHead">
          <h2>최근 주문 {data.count}건</h2>
          <span className="muted">실시간 운영 원장</span>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr><th>채널</th><th>주문번호</th><th>수취인</th><th>상품수</th><th>금액</th><th>예외</th><th>상태</th></tr>
            </thead>
            <tbody>
              {data.items.map((row) => (
                <tr key={row.id}>
                  <td>{row.platform}</td>
                  <td className="mono">{row.external_order_id}</td>
                  <td>{row.receiver_name || "—"}</td>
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
    </PageShell>
  );
}
