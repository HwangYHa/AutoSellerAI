export function koStatus(value: string | null | undefined) {
  const key = String(value ?? "").trim().toLowerCase();
  const map: Record<string, string> = {
    active: "활성",
    paused: "중지",
    draft: "초안",
    review: "검토",
    ready: "준비됨",
    archived: "보관",
    new: "신규",
    exception: "오류",
    ready_to_fulfill: "발주 대기",
    fulfilling: "처리 중",
    shipped: "배송 중",
    completed: "완료",
    cancelled: "취소",
    pending: "대기",
    approved: "승인됨",
    rejected: "거절됨",
    processing: "처리 중",
    succeeded: "성공",
    success: "성공",
    failed: "실패",
    orphaned: "고아 작업",
    queued: "대기",
    running: "실행 중",
    dead: "수동 확인 필요",
    retry: "재시도",
    configured: "설정됨",
    not_configured: "미설정",
    unknown: "알 수 없음",
    enabled: "활성",
    disabled: "비활성",
    settled: "정산 완료",
    provisional: "잠정",
    estimated: "추정",
    adjusted: "조정됨",
    ok: "정상",
    degraded: "주의",
    down: "중단",
    pass: "통과",
    fail: "실패",
    warning: "경고",
    blocked: "차단됨",
    local: "로컬",
    session: "세션",
  };
  return map[key] ?? (value || "—");
}

export function koRisk(value: string | null | undefined) {
  const key = String(value ?? "").trim().toLowerCase();
  const map: Record<string, string> = {
    low: "낮음",
    medium: "보통",
    high: "높음",
    critical: "매우 높음",
    ok: "정상",
  };
  return map[key] ?? (value || "—");
}

export function koRole(value: string | null | undefined) {
  const key = String(value ?? "").trim().toLowerCase();
  const map: Record<string, string> = {
    viewer: "조회 전용",
    operator: "운영자",
    admin: "관리자",
    owner: "소유자",
  };
  return map[key] ?? (value || "—");
}

export function koTask(value: string | null | undefined) {
  const key = String(value ?? "").trim();
  const map: Record<string, string> = {
    catalog_sync: "판매상품 동기화",
    claim_sync: "취소·반품·교환 동기화",
    data_reconcile: "데이터 정합성 복구",
    fulfillment_cycle: "발주·송장 자동 처리",
    inquiry_sync: "상품·구매자 문의 수집",
    inventory_automation: "재고 자동화",
    order_sync: "신규 주문 수집",
    payment_sync: "결제 상태 확인",
    pricing_watch: "가격·마진 감시",
    settlement_sync: "판매채널 정산 수집",
    supplier_offer_sync: "공급처 가격·재고 갱신",
    order_mapping: "주문 품목 자동 매핑",
    ad_cost_attribution: "광고비 자동 귀속",
    learning_refresh: "확정 실적 학습 갱신",
  };
  return map[key] ?? (key || "—");
}

export function koQueue(value: string | null | undefined) {
  const key = String(value ?? "").trim();
  const map: Record<string, string> = {
    "order.collect": "주문 수집",
    "marketplace.sync": "판매채널 동기화",
    automation: "자동화",
    pricing: "가격 관리",
    settlement: "정산",
    procurement: "공급처 조달",
    fulfillment: "배송 이행",
    inventory: "재고 관리",
  };
  return map[key] ?? (key || "—");
}

export function koAction(value: string | null | undefined) {
  const key = String(value ?? "").trim();
  const map: Record<string, string> = {
    "marketplace.price.update": "판매가 변경",
    "marketplace.stock.update": "재고 변경",
    "marketplace.tracking.register": "송장 등록",
    "marketplace.publish": "상품 등록",
    "supplier.order": "공급처 발주",
  };
  return map[key] ?? (key || "—");
}

export function koCapability(value: string) {
  const map: Record<string, string> = {
    products: "상품",
    orders: "주문",
    price: "가격",
    stock: "재고",
    tracking: "송장",
    search: "검색",
    cost: "원가",
    purchase: "발주",
  };
  return map[value] ?? value;
}

export function koField(value: string) {
  const map: Record<string, string> = {
    sku: "SKU",
    product_name: "상품명",
    name: "이름",
    platform: "판매채널",
    status: "상태",
    risk: "위험도",
    margin: "마진",
    margin_rate: "마진율",
    sale_price_krw: "판매가",
    supply_price_krw: "공급가",
    revenue_krw: "매출",
    profit_krw: "순이익",
    stock_qty: "재고",
    count: "건수",
    reason: "사유",
    action: "작업",
    action_type: "작업 유형",
    created_at: "생성 시각",
    updated_at: "수정 시각",
    ordered_at: "주문 시각",
    supplier: "공급처",
    supplier_name: "공급처",
    title: "제목",
    summary: "요약",
  };
  return map[value] ?? value;
}

export function koBool(value: boolean) {
  return value ? "예" : "아니요";
}
