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
