import Link from "next/link";
import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type Collection, type OrderRow, type ProductRow, type SettlementBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";

const won = new Intl.NumberFormat("ko-KR");
const friendly = (value: number) => `₩${won.format(value)}`;

export default async function MobileHome() {
  await commerceGet<AuthMe>("/auth/me");
  const [ordersResult, productsResult, settlementResult] = await Promise.allSettled([
    commerceGet<Collection<OrderRow>>("/orders?limit=10"),
    commerceGet<Collection<ProductRow>>("/products?limit=10"),
    commerceGet<SettlementBoard>("/settlement?limit=10"),
  ] as const);
  const orders = ordersResult.status === "fulfilled" ? ordersResult.value.items : [];
  const products = productsResult.status === "fulfilled" ? productsResult.value.items : [];
  const settlement = settlementResult.status === "fulfilled" ? settlementResult.value : null;
  const failures = [
    ordersResult.status === "rejected" ? "주문" : "",
    productsResult.status === "rejected" ? "상품" : "",
    settlementResult.status === "rejected" ? "정산" : "",
  ].filter(Boolean);
  return <PageShell
    eyebrow="개인 전용 · 모바일 운영"
    title="모바일 운영센터"
    description="휴대폰에서 주문·상품·공급처 매핑·정산을 빠르게 확인합니다. 외부 상태를 변경하는 작업은 기존 승인 절차를 따릅니다.">
    {failures.length ? <div className="errorBanner" role="alert">{failures.join("·")} 조회 실패. API 연결 및 /operations 상태를 확인하세요.</div> : null}
    <div className="mobileHomeQuick">
      <Link href="/orders" className="mobileHomeTile"><strong>주문 관리</strong><small>조회 · 예외 · 보류</small></Link>
      <Link href="/products" className="mobileHomeTile"><strong>상품 관리</strong><small>공급처 · 재고 · 상태</small></Link>
      <Link href="/settlement" className="mobileHomeTile"><strong>정산 관리</strong><small>순이익 · 비용 미확인</small></Link>
      <Link href="/sku-matching" className="mobileHomeTile"><strong>SKU 매칭</strong><small>수동 검토 · 연결</small></Link>
      <Link href="/quick-collect" className="mobileHomeTile"><strong>퀵수집</strong><small>주문 · 공급정보 동기화</small></Link>
      <Link href="/operations" className="mobileHomeTile"><strong>작업 관리</strong><small>큐 · 오류 · 복구</small></Link>
    </div>
    <div className="mobileHomeStats">
      <article className="metricCard"><span>최근 주문 미리보기</span><strong>{orders.length}건</strong><small>최신 10건 기준</small></article>
      <article className="metricCard"><span>최근 상품 미리보기</span><strong>{products.length}건</strong><small>최신 10건 기준</small></article>
      <article className="metricCard"><span>확정 순이익</span><strong>{settlement ? friendly(settlement.metrics.confirmed_net_profit_krw) : "확인 불가"}</strong><small>전체 조회 기준</small></article>
      <article className="metricCard"><span>정산 비용 누락</span><strong>{settlement ? `${settlement.metrics.cost_incomplete_lines}건` : "확인 불가"}</strong><small>전체 조회 기준</small></article>
    </div>
    <section className="panel mobileHomeSection">
      <div className="panelHead"><h2>최근 주문</h2><Link className="ghostButton" href="/orders">주문 전체</Link></div>
      <div className="mobileHomeList">{orders.map(row => <Link href={`/orders?selected=${row.id}`} key={row.id} className="mobileHomeRow">
        <div><small>{row.platform} · {row.external_order_id}</small><strong>{row.product_names[0] || "상품명 미확인"}</strong></div>
        <div><b>{friendly(row.amount_krw)}</b><span>{koStatus(row.status)}</span></div>
      </Link>)}{!orders.length && <p className="muted">최근 주문 없음 또는 API 확인 필요</p>}</div>
    </section>
    <section className="panel mobileHomeSection">
      <div className="panelHead"><h2>최근 상품</h2><Link className="ghostButton" href="/products">상품 전체</Link></div>
      <div className="mobileHomeList">{products.map(row => <Link href={`/products?selected=${row.id}`} key={row.id} className="mobileHomeRow">
        <div><small>{row.sku}</small><strong>{row.name}</strong></div>
        <div><b>{koStatus(row.status)}</b><span>{row.supplier_name || "공급처 미연결"}</span></div>
      </Link>)}{!products.length && <p className="muted">등록 상품 없음 또는 API 확인 필요</p>}</div>
    </section>
    <section className="panel mobileHomeSection">
      <div className="panelHead"><h2>운영 도움말</h2><Link className="ghostButton" href="/help">사용자 매뉴얼</Link></div>
      <p className="muted">외부에서는 Tailscale 사설 HTTPS로 접속하세요. 외부 포트 포워딩이나 Funnel 공개는 사용하지 않습니다.</p>
    </section>
  </PageShell>;
}
