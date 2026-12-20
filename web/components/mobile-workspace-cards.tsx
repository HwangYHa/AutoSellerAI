"use client";

import Link from "next/link";
import type { OrderRow, ProductRow, SettlementBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";

const currency = new Intl.NumberFormat("ko-KR");
const krw = (amount: number) => `₩${currency.format(amount)}`;

export function MobileOrderCards({
  items, selected, toggle, hrefFor,
}: {
  items: OrderRow[];
  selected: ReadonlySet<number>;
  toggle: (id: number) => void;
  hrefFor: (id: number) => string;
}) {
  return <div className="mobileOperatorCards" aria-label="모바일 주문 카드">
    {items.map(row => {
      const risky = row.exception_count > 0 || row.mapping_exception_count > 0 ||
        row.shipment_hold_count > 0 || row.claim_blocked_count > 0;
      return <article className="mobileOperatorCard" key={row.id}>
        <div className="mobileCardHead">
          <div><small className="mobileCardEyebrow">{row.platform} · 주문</small>
            <strong className="mobileCardIdentifier">{row.external_order_id}</strong></div>
          <span className={risky ? "riskPill" : "statePill"}>{koStatus(row.status)}</span>
        </div>
        <strong className="mobileCardTitle">{row.product_names[0] || "상품명 미확인"}</strong>
        {row.item_count > 1 ? <small>외 {row.item_count - 1}품목</small> : null}
        <div className="mobileCardFacts">
          <div><span>주문금액</span><strong>{krw(row.amount_krw)}</strong></div>
          <div><span>공급처</span><strong>{row.supplier_codes.join(", ") || "미지정"}</strong></div>
          <div><span>매칭 점수</span><strong>{row.mapping_score_avg}/100</strong></div>
          <div><span>송장대기</span><strong>{row.tracking_wait_count}건</strong></div>
        </div>
        {risky ? <p className="mobileCardWarning">매핑 {row.mapping_exception_count} · 예외 {row.exception_count} · 보류 {row.shipment_hold_count} · 클레임 {row.claim_blocked_count}</p> : null}
        <div className="mobileCardActions">
          <label className="mobileCardSelect"><input type="checkbox" checked={selected.has(row.id)}
            onChange={() => toggle(row.id)} aria-label={`주문 ${row.external_order_id} 선택`}/> 선택</label>
          <Link className="primaryButton" href={hrefFor(row.id)}>주문 상세</Link>
        </div>
      </article>;
    })}
    {!items.length && <div className="mobileCardEmpty">검색된 주문이 없습니다.</div>}
  </div>;
}

export function MobileProductCards({
  items, selected, toggle, hrefFor,
}: {
  items: ProductRow[];
  selected: ReadonlySet<number>;
  toggle: (id: number) => void;
  hrefFor: (id: number) => string;
}) {
  return <div className="mobileOperatorCards" aria-label="모바일 상품 카드">
    {items.map(row => {
      const needsSupplier = row.fulfillment_mode === "dropship" && row.supplier_count === 0;
      return <article className="mobileOperatorCard" key={row.id}>
        <div className="mobileCardHead">
          <div><small className="mobileCardEyebrow">SKU · {row.sku}</small></div>
          <span className={needsSupplier ? "riskPill" : "statePill"}>{needsSupplier ? "공급처 미연결" : koStatus(row.status)}</span>
        </div>
        <strong className="mobileCardTitle">{row.name}</strong>
        <div className="mobileCardFacts">
          <div><span>공급처</span><strong>{row.supplier_name || "미지정"}</strong></div>
          <div><span>공급가</span><strong>{row.best_supply_price_krw > 0 ? krw(row.best_supply_price_krw) : "미확인"}</strong></div>
          <div><span>공급처 재고</span><strong>{row.supplier_stock_qty === null ? "미확인" : `${currency.format(row.supplier_stock_qty)}개`}</strong></div>
          <div><span>채널</span><strong>{row.channels.join(", ") || "미등록"}</strong></div>
        </div>
        {needsSupplier ? <p className="mobileCardWarning">위탁판매 상품의 실제 공급처 검증이 필요합니다.</p> : null}
        <div className="mobileCardActions">
          <label className="mobileCardSelect"><input type="checkbox" checked={selected.has(row.id)}
            onChange={() => toggle(row.id)} aria-label={`상품 ${row.sku} 선택`}/> 선택</label>
          <Link className="ghostButton" href={`/products/mapping/${row.id}`}>공급처</Link>
          <Link className="primaryButton" href={hrefFor(row.id)}>상품 상세</Link>
        </div>
      </article>;
    })}
    {!items.length && <div className="mobileCardEmpty">검색된 상품이 없습니다.</div>}
  </div>;
}

export function MobileSettlementCards({
  items,
}: { items: SettlementBoard["items"] }) {
  return <div className="mobileOperatorCards" aria-label="모바일 정산 카드">
    {items.map(row => <article className="mobileOperatorCard" key={row.settlement_line_id}>
      <div className="mobileCardHead">
        <div><small className="mobileCardEyebrow">{row.platform} · {row.external_order_id}</small></div>
        <span className={row.is_finalized && row.core_cost_complete ? "statePill" : "riskPill"}>
          {row.is_finalized && row.core_cost_complete ? "확정" : row.core_cost_complete ? "잠정" : "비용 누락"}
        </span>
      </div>
      <strong className="mobileCardTitle">{row.product_name || row.sku || "상품명 미확인"}</strong>
      <div className="mobileCardFacts">
        <div><span>매출</span><strong>{krw(row.gross_revenue_krw)}</strong></div>
        <div><span>기록 총비용</span><strong>{krw(row.total_cost_krw)}</strong></div>
        <div><span>{row.is_finalized ? "확정 순이익" : "기록 기준 잠정 순이익"}</span>
          <strong className={row.net_profit_krw < 0 ? "dangerText" : ""}>{krw(row.net_profit_krw)}</strong></div>
        <div><span>마진</span><strong>{(row.margin_rate * 100).toFixed(1)}%</strong></div>
      </div>
      {!row.core_cost_complete ? <p className="mobileCardWarning">미확인 비용: {row.missing_costs.join(", ") || "원장 확인 필요"}</p> : null}
      <div className="mobileCardActions">
        <Link className="primaryButton" href={`/orders?selected=${row.order_id}`}>주문 상세</Link>
        {row.product_id ? <Link className="ghostButton" href={`/products?selected=${row.product_id}`}>상품 보기</Link> : null}
      </div>
    </article>)}
    {!items.length && <div className="mobileCardEmpty">검색된 정산 원장이 없습니다.</div>}
  </div>;
}
