const baseUrl =
  process.env.SELLER_API_INTERNAL_URL?.replace(/\/$/, "") ??
  "http://127.0.0.1:8001";

const tenantId = process.env.AUTOSELLER_TENANT_ID ?? "1";
const token = process.env.SELLER_API_TOKEN ?? "";

export async function commerceGet<T>(path: string): Promise<T> {
  const headers: Record<string, string> = {
    "X-AutoSeller-Tenant": tenantId,
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`${baseUrl}/api/v4${path}`, {
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Commerce API ${response.status}: ${detail.slice(0, 300)}`);
  }
  return (await response.json()) as T;
}

export type Overview = {
  metrics: {
    products: number;
    active_listings: number;
    open_orders: number;
    revenue_krw: number;
    profit_krw: number;
  };
  attention: {
    pending_approvals: number;
    failed_tasks: number;
    pending_outbox: number;
  };
};

export type ProductRow = {
  id: number;
  sku: string;
  name: string;
  brand: string;
  category: string;
  status: string;
  product_type: string;
  channels: string[];
  listing_count: number;
  updated_at: string;
};

export type OrderRow = {
  id: number;
  platform: string;
  account_key: string;
  external_order_id: string;
  status: string;
  receiver_name: string;
  item_count: number;
  exception_count: number;
  amount_krw: number;
  ordered_at: string;
};

export type Collection<T> = {
  items: T[];
  count: number;
  limit: number;
  offset: number;
};


export type FulfillmentBoard = {
  metrics: {
    total: number;
    approval_wait: number;
    ordering: number;
    ordered: number;
    tracking_wait: number;
    shipped: number;
    exceptions: number;
  };
  items: Array<{
    order_item_id: number;
    order_id: number;
    platform: string;
    external_order_id: string;
    external_item_id: string;
    product_name: string;
    quantity: number;
    sale_amount_krw: number;
    item_status: string;
    fulfillment_id: number | null;
    fulfillment_status: string;
    supplier_code: string;
    supplier_order_id: string;
    cost_amount_krw: number;
    delivery_company: string;
    tracking_number: string;
    invoice_registered: boolean;
    error: string;
    ordered_at: string;
  }>;
};

export type PricingBoard = {
  metrics: {
    listings: number;
    profitable: number;
    below_target: number;
    cost_unknown: number;
    negative_margin: number;
  };
  policy: {
    target_margin_rate: number;
    fallback_fee_rate: Record<string, number>;
    fee_estimated: boolean;
  };
  items: Array<{
    listing_id: number;
    product_id: number;
    sku: string;
    product_name: string;
    platform: string;
    listing_status: string;
    external_product_id: string;
    sale_price_krw: number;
    supply_price_krw: number;
    supplier_shipping_krw: number;
    estimated_fee_rate: number;
    estimated_fee_krw: number;
    estimated_contribution_krw: number;
    estimated_margin_rate: number;
    target_margin_rate: number;
    recommended_price_krw: number;
    risk: string;
    supplier_stock_qty: number | null;
    offer_last_synced_at: string | null;
    listing_updated_at: string;
    estimation_note: string;
  }>;
};

export type JobRow = {
  id: number;
  task_type: string;
  queue: string;
  status: string;
  progress_pct: number;
  error: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
};

export type OutboxRow = {
  id: number;
  event_type: string;
  aggregate_type: string;
  aggregate_id: string;
  status: string;
  attempts: number;
  max_attempts: number;
  last_error: string;
  created_at: string;
  processed_at: string | null;
};

export type TransitionRow = {
  id: number;
  entity_type: string;
  entity_id: string;
  from_state: string;
  to_state: string;
  reason: string;
  actor: string;
  created_at: string;
};


export type InventoryBoard = {
  metrics: {
    products: number;
    known_stock: number;
    unknown_stock: number;
    low_stock: number;
    sold_out: number;
    stale: number;
    auto_sold_out: number;
  };
  freshness_hours: number;
  items: Array<{
    product_id: number;
    sku: string;
    product_name: string;
    product_status: string;
    product_type: string;
    observed_stock: number | null;
    safety_stock: number;
    reserved_qty: number;
    sellable_stock: number | null;
    offer_count: number;
    best_supply_price_krw: number;
    best_shipping_fee_krw: number;
    active_listing_count: number;
    paused_listing_count: number;
    auto_soldout_enabled: boolean;
    sellable: boolean;
    auto_sold_out: boolean;
    low_stock_confirmations: number;
    restock_confirmations: number;
    last_action: string;
    last_error: string;
    last_checked_at: string | null;
    offer_last_synced_at: string | null;
    risk: string;
  }>;
};

export type SettlementBoard = {
  metrics: {
    lines: number;
    gross_revenue_krw: number;
    supply_cost_krw: number;
    platform_fee_krw: number;
    shipping_cost_krw: number;
    ad_cost_krw: number;
    return_cost_krw: number;
    tax_cost_krw: number;
    total_cost_krw: number;
    net_profit_krw: number;
    settled_lines: number;
    provisional_lines: number;
    margin_rate: number;
  };
  items: Array<{
    settlement_line_id: number;
    order_item_id: number;
    platform: string;
    external_order_id: string;
    external_item_id: string;
    product_name: string;
    quantity: number;
    status: string;
    gross_revenue_krw: number;
    supply_cost_krw: number;
    platform_fee_krw: number;
    shipping_cost_krw: number;
    ad_cost_krw: number;
    return_cost_krw: number;
    tax_cost_krw: number;
    net_profit_krw: number;
    margin_rate: number;
    settled_at: string | null;
    updated_at: string;
  }>;
};
