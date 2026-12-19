import { redirect } from "next/navigation";
import { cookies } from "next/headers";

export const sellerApiBaseUrl =
  process.env.SELLER_API_INTERNAL_URL?.replace(/\/$/, "") ??
  "http://127.0.0.1:8001";

const tenantId = process.env.AUTOSELLER_TENANT_ID ?? "1";
const token = process.env.SELLER_API_TOKEN ?? "";

async function apiHeaders(contentType = false): Promise<Record<string, string>> {
  const headers: Record<string, string> = {
    "X-AutoSeller-Tenant": tenantId,
  };
  if (contentType) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const store = await cookies();
  const session = store.get("autoseller_session")?.value ?? "";
  if (session) {
    headers["X-AutoSeller-Session"] = session;
  }
  return headers;
}

export async function commerceAuthWrite<T>(
  path: string,
  body: unknown,
): Promise<T> {
  const headers: Record<string, string> = {"Content-Type": "application/json"};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const response = await fetch(`${sellerApiBaseUrl}/api/v4${path}`, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Commerce API ${response.status}: ${detail.slice(0, 500)}`);
  }
  return (await response.json()) as T;
}

async function commerceFailure(response: Response, path: string) {
  const raw = await response.text();
  try {
    const data = JSON.parse(raw) as { detail?: string };
    if (response.status === 404 && data.detail === "Not Found" && /^\/(orders\/(collect|sync\/status)|integrations\/settings)/.test(path)) {
      return new Error("주문·연동 API 버전이 화면과 다릅니다. seller-api와 web-console을 같은 버전으로 다시 빌드하세요.");
    }
    if (typeof data.detail === "string") return new Error(data.detail.slice(0, 300));
  } catch {}
  return new Error(`Commerce API ${response.status} · ${path.split("?")[0]}`);
}

export type OrderSyncStatus = {
  automatic: boolean;
  interval_minutes: number;
  channels: string[];
  latest: { id: number; status: string; error: string; new: number; collected?: Record<string, number> } | null;
  last_success_at: string | null;
};

export type IntegrationSettings = {
  can_save: boolean;
  profiles: {
    code: string;
    name: string;
    fields: { key: string; label: string; saved: boolean; configured: boolean }[];
  }[];
};

export async function commerceWrite<T>(
  path: string,
  body: unknown,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const headers = await apiHeaders(true);

  const response = await fetch(`${sellerApiBaseUrl}/api/v4${path}`, {
    method,
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    throw await commerceFailure(response, path);
  }
  return (await response.json()) as T;
}

export async function commerceGet<T>(path: string): Promise<T> {
  const headers = await apiHeaders(false);

  const response = await fetch(`${sellerApiBaseUrl}/api/v4${path}`, {
    headers,
    cache: "no-store",
  });
  if (response.status === 401) {
    redirect("/login");
  }
  if (!response.ok) {
    throw await commerceFailure(response, path);
  }
  return (await response.json()) as T;
}


const socialBaseUrl =
  process.env.SOCIAL_API_INTERNAL_URL?.replace(/\/$/, "") ??
  "http://social-api:8000";

export async function sellerV3Get<T>(path: string): Promise<T> {
  const headers = await apiHeaders(false);
  const response = await fetch(`${sellerApiBaseUrl}/api/v3${path}`, {
    headers,
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Seller API ${response.status}: ${detail.slice(0, 500)}`);
  }
  return (await response.json()) as T;
}

export async function sellerV3Write<T>(
  path: string,
  body: unknown,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const headers = await apiHeaders(true);
  const response = await fetch(`${sellerApiBaseUrl}/api/v3${path}`, {
    method,
    headers,
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Seller API ${response.status}: ${detail.slice(0, 500)}`);
  }
  return (await response.json()) as T;
}

export async function socialGet<T>(path: string): Promise<T> {
  const response = await fetch(`${socialBaseUrl}${path}`, {
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Social API ${response.status}: ${detail.slice(0, 500)}`);
  }
  return (await response.json()) as T;
}

export async function socialWrite<T>(
  path: string,
  body: unknown,
  method: "POST" | "PUT" = "POST",
): Promise<T> {
  const response = await fetch(`${socialBaseUrl}${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`Social API ${response.status}: ${detail.slice(0, 500)}`);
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

export type FulfillmentMode = "dropship" | "stocked" | "made_to_order" | "oem" | "manual";

export type ProductRow = {
  id: number;
  sku: string;
  name: string;
  brand: string;
  category: string;
  status: string;
  product_type: string;
  fulfillment_mode: FulfillmentMode;
  channels: string[];
  listing_count: number;
  active_listing_count: number;
  paused_listing_count: number;
  supplier_count: number;
  supplier_name: string;
  best_supply_price_krw: number;
  supplier_stock_qty: number | null;
  min_sale_price_krw: number;
  max_sale_price_krw: number;
  updated_at: string;
};

export type SupplierMappingBoard = {
  metrics: {
    products: number;
    needs_supplier_mapping: number;
    needs_verification: number;
    ready: number;
    no_offer: number;
    not_required: number;
  };
  items: Array<{
    product_id: number;
    sku: string;
    product_name: string;
    brand: string;
    category: string;
    product_status: string;
    fulfillment_mode: FulfillmentMode;
    channels: string[];
    mapping_status: "READY" | "NEEDS_VERIFICATION" | "NEEDS_SUPPLIER_MAPPING" | "NO_OFFER" | "NOT_REQUIRED";
    placeholder_suppliers: string[];
    real_suppliers: string[];
    real_offer_count: number;
    verified_ready_offer_count: number;
    best_supply_price_krw: number;
    stock_qty: number | null;
    issues: string[];
    updated_at: string;
  }>;
  count: number;
  limit: number;
  offset: number;
};

export type SupplierCandidateSearch = {
  ok: boolean;
  product: {
    id: number;
    sku: string;
    name: string;
    brand: string;
    category: string;
  };
  keyword: string;
  supplier_code: string;
  sources: Array<{
    supplier_code: string;
    available: boolean;
    count: number;
    error: string;
  }>;
  items: Array<{
    supplier_code: string;
    supplier_product_id: string;
    name: string;
    source_url: string;
    supply_price_krw: number;
    stock_qty: number | null;
    shipping_fee_krw: number | null;
    moq: number | null;
    category: string;
    brand: string;
    origin: string;
    image_url: string;
    option_groups: number;
    similarity: number;
    evidence: {
      price_known: boolean;
      stock_known: boolean;
      stock_qty: number | null;
      shipping_fee_known: boolean;
      shipping_fee_krw: number | null;
      moq_known: boolean;
      moq: number | null;
      variant_identity_verified: boolean;
    };
    ready_after_link: boolean;
  }>;
  count: number;
  marketplace_mutations_performed: number;
  supplier_mutations_performed: number;
};

export type SupplierOfferVerificationBoard = {
  ok: boolean;
  product: {
    id: number;
    sku: string;
    name: string;
  };
  items: Array<{
    offer_id: number;
    supplier_code: string;
    supplier_name: string;
    supplier_product_id: string;
    supplier_variant_id: string;
    source_url: string;
    supply_price_krw: number;
    shipping_fee_krw: number;
    stock_qty: number | null;
    moq: number;
    lead_time_days: number;
    verification: {
      price_known: boolean;
      shipping_fee_known: boolean;
      stock_known: boolean;
      moq_known: boolean;
      variant_identity_verified: boolean;
      online_sale_allowed: boolean;
      authenticity_evidence_available: boolean;
      verification_source: string;
      note: string;
      verified_at: string | null;
      updated_at: string | null;
    };
    dropship_order_ready: boolean;
  }>;
  count: number;
};

export type SupplierOfferVerificationResult = {
  ok: boolean;
  product_id: number;
  offer_id: number;
  supplier_code: string;
  supplier_product_id: string;
  dropship_order_ready: boolean;
  verification: {
    supply_price_krw: number;
    shipping_fee_krw: number;
    stock_qty: number | null;
    moq: number;
    price_known: boolean;
    shipping_fee_known: boolean;
    stock_known: boolean;
    moq_known: boolean;
    variant_identity_verified: boolean;
    online_sale_allowed: boolean;
    authenticity_evidence_available: boolean;
    verification_source: string;
    note: string;
  };
  marketplace_mutations_performed: number;
  supplier_mutations_performed: number;
};

export type SupplierLinkResult = {
  ok: boolean;
  product_id: number;
  supplier_code: string;
  supplier_product_id: string;
  offer_ids: number[];
  verification_ids: number[];
  dropship_order_ready: boolean;
  verification: Record<string, boolean>;
  data_quality_errors: string[];
  compliance_unknowns: string[];
  marketplace_mutations_performed: number;
  supplier_mutations_performed: number;
};

export type OrderRow = {
  id: number;
  platform: string;
  account_key: string;
  external_order_id: string;
  status: string;
  receiver_name: string;
  item_count: number;
  order_item_ids: number[];
  product_names: string[];
  exception_count: number;
  mapping_ready_count: number;
  mapping_exception_count: number;
  mapping_score_min: number;
  mapping_score_avg: number;
  shipment_hold_count: number;
  claim_blocked_count: number;
  tracking_wait_count: number;
  supplier_codes: string[];
  fulfillment_states: string[];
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
    fulfillment_mode: FulfillmentMode;
    supplier_code: string;
    supplier_order_id: string;
    cost_amount_krw: number;
    supply_cost_known: boolean;
    shipping_cost_known: boolean;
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
    cost_verified: number;
    cost_unverified: number;
    no_supplier_offer: number;
    negative_margin: number;
    proposal_eligible: number;
    not_applicable: number;
  };
  policy: {
    target_margin_rate: number;
    max_price_increase_rate: number;
    fallback_fee_rate: Record<string, number>;
    fee_estimated: boolean;
    supplier_cost_requires_verification: boolean;
    internal_cost_requires_verification: boolean;
    supported_fulfillment_modes: FulfillmentMode[];
  };
  items: Array<{
    listing_id: number;
    product_id: number;
    offer_id: number | null;
    fulfillment_mode: FulfillmentMode;
    cost_source: "supplier_offer" | "internal_profile";
    supplier_code: string;
    verification_source: string;
    sku: string;
    product_name: string;
    brand: string;
    platform: string;
    listing_status: string;
    external_product_id: string;
    sale_price_krw: number;
    cost_verified: boolean;
    cost_status: "VERIFIED" | "UNVERIFIED" | "NO_OFFER";
    real_offer_count: number;
    verified_cost_offer_count: number;
    supply_price_krw: number;
    supplier_shipping_krw: number;
    estimated_fee_rate: number;
    estimated_fee_krw: number;
    estimated_contribution_krw: number;
    estimated_margin_rate: number;
    target_margin_rate: number;
    bep_price_krw: number;
    uncapped_target_price_krw: number;
    recommended_price_krw: number;
    recommendation_capped: boolean;
    max_price_increase_rate: number;
    proposal_eligible: boolean;
    risk: "OK" | "BELOW_TARGET" | "NEGATIVE" | "COST_UNKNOWN";
    supplier_stock_qty: number | null;
    stock_verified: boolean;
    offer_last_synced_at: string | null;
    listing_updated_at: string;
    estimation_note: string;
  }>;
  count: number;
  limit: number;
  offset: number;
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
    stock_verified: number;
    stock_unverified: number;
    no_supplier_offer: number;
    low_stock: number;
    sold_out: number;
    stale: number;
    auto_sold_out: number;
    proposal_eligible: number;
  };
  freshness_hours: number;
  policy: {
    verified_stock_required: boolean;
    stale_stock_can_mutate: boolean;
    auto_soldout_default: boolean;
    stocked_multi_variant_can_auto_mutate: boolean;
    non_stock_modes: FulfillmentMode[];
  };
  items: Array<{
    product_id: number;
    sku: string;
    product_name: string;
    brand: string;
    product_status: string;
    product_type: string;
    fulfillment_mode: FulfillmentMode;
    stock_applicable: boolean;
    internal_stock_ambiguous: boolean;
    observed_stock: number | null;
    stock_verified: boolean;
    stock_status: "VERIFIED" | "UNVERIFIED" | "NO_OFFER" | "NOT_APPLICABLE";
    real_offer_count: number;
    verified_stock_offer_count: number;
    safety_stock: number;
    reserved_qty: number;
    threshold_stock: number;
    sellable_stock: number | null;
    best_supply_price_krw: number;
    best_shipping_fee_krw: number;
    supplier_code: string;
    active_listing_count: number;
    paused_listing_count: number;
    listing_count: number;
    auto_soldout_enabled: boolean;
    sellable: boolean;
    auto_sold_out: boolean;
    low_stock_confirmations: number;
    restock_confirmations: number;
    last_action: string;
    last_error: string;
    last_checked_at: string | null;
    offer_last_synced_at: string | null;
    is_stale: boolean;
    risk: "UNKNOWN" | "STALE" | "SOLD_OUT" | "LOW" | "OK";
    proposal_action: "" | "sold_out" | "restore";
    proposal_eligible: boolean;
  }>;
  count: number;
  limit: number;
  offset: number;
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
    other_cost_krw: number;
    total_cost_krw: number;
    net_profit_krw: number;
    confirmed_net_profit_krw: number;
    settled_lines: number;
    finalized_lines: number;
    provisional_lines: number;
    core_complete_lines: number;
    cost_incomplete_lines: number;
    negative_lines: number;
    ad_attributed_lines: number;
    missing_settlement_items: number;
    margin_rate: number;
    core_complete_rate: number;
  };
  policy: {
    profit_scope: string;
    core_complete_requires: string[];
    ad_zero_is_ambiguous: boolean;
    ad_attribution_states: string[];
    final_profit_supported: boolean;
    final_profit_claimed: boolean;
  };
  platforms: Array<{
    platform: string;
    lines: number;
    gross_revenue_krw: number;
    total_cost_krw: number;
    net_profit_krw: number;
    negative_lines: number;
    cost_incomplete_lines: number;
    margin_rate: number;
  }>;
  items: Array<{
    settlement_line_id: number;
    order_item_id: number;
    order_id: number;
    product_id: number | null;
    sku: string;
    platform: string;
    external_order_id: string;
    external_item_id: string;
    product_name: string;
    quantity: number;
    order_status: string;
    status: string;
    gross_revenue_krw: number;
    supply_cost_krw: number;
    platform_fee_krw: number;
    shipping_cost_krw: number;
    ad_cost_krw: number;
    return_cost_krw: number;
    tax_cost_krw: number;
    other_cost_krw: number;
    total_cost_krw: number;
    net_profit_krw: number;
    margin_rate: number;
    revenue_known: boolean;
    supply_cost_known: boolean;
    shipping_cost_known: boolean;
    platform_fee_known: boolean;
    core_cost_complete: boolean;
    missing_costs: string[];
    ad_cost_attributed: boolean;
    ad_cost_status: "NOT_RUN" | "UNATTRIBUTED" | "ATTRIBUTED";
    settlement_stage: "estimated" | "confirmed";
    is_finalized: boolean;
    channel_settlement_linked: boolean;
    supplier_offer_id: number | null;
    fulfillment_mode: FulfillmentMode;
    supplier_code: string;
    fulfillment_status: string;
    profit_confidence: "LOW" | "PROVISIONAL" | "CORE_COMPLETE" | "FINAL";
    risk: "COST_GAP" | "NEGATIVE" | "PROVISIONAL" | "OK";
    settled_at: string | null;
    finalized_at: string | null;
    ordered_at: string;
    updated_at: string;
    profit_scope_note: string;
  }>;
  count: number;
  limit: number;
  offset: number;
};


export type AutomationBoard = {
  metrics: {
    workflow_rules: number;
    enabled_rules: number;
    scheduler_rules: number;
    enabled_schedulers: number;
    action_proposals: number;
    pending_approvals: number;
    workflow_runs: number;
    failed_runs: number;
    partial_runs: number;
  };
  rules: Array<{
    id: number;
    name: string;
    description: string;
    trigger_type: string;
    conditions: Array<Record<string, unknown>>;
    actions: Array<Record<string, unknown>>;
    risk_mode: string;
    enabled: boolean;
    priority: number;
    trigger_count: number;
    last_triggered_at: string | null;
    last_result: Record<string, unknown>;
    updated_at: string;
  }>;
  schedulers: Array<{
    id: number;
    task_type: string;
    enabled: boolean;
    interval_minutes: number;
    queue_name: string;
    payload: Record<string, unknown>;
    description: string;
    last_enqueued_at: string | null;
    scope: string;
  }>;
  proposals: AIActionProposal[];
  runs: Array<{
    id: number;
    rule_id: number | null;
    rule_name: string;
    event_type: string;
    source_event_id: string;
    status: string;
    action_count: number;
    facts: Record<string, unknown>;
    result: Record<string, unknown>;
    error: string;
    started_at: string;
    finished_at: string | null;
  }>;
};

export type WorkflowCatalog = {
  triggers: Array<{
    event_type: string;
    label: string;
    group: string;
    description: string;
    facts: Array<{
      field: string;
      label: string;
      type: "string" | "number" | "boolean" | "datetime";
    }>;
  }>;
  condition_operators: Array<{
    value: string;
    label: string;
    types: string[];
  }>;
  risk_modes: Array<{
    value: "suggest" | "approval" | "auto_safe";
    label: string;
    description: string;
  }>;
  proposal_actions: Array<{
    action_type: string;
    label: string;
    description: string;
    risk_level: string;
    payload_fields: Array<{
      name: string;
      label: string;
      type: "string" | "number" | "boolean";
      required: boolean;
    }>;
  }>;
  safe_tasks: Array<{
    task_type: string;
    label: string;
    description: string;
    params: Array<{
      name: string;
      label: string;
      type: "string" | "number" | "boolean";
      default?: string | number | boolean;
      min?: number;
    }>;
  }>;
  binding_syntax: string;
  dangerous_tasks_hidden: string[];
};

export type IntegrationBoard = {
  metrics: {
    marketplaces: number;
    marketplaces_configured: number;
    suppliers: number;
    suppliers_configured: number;
  };
  marketplaces: Array<{
    id: number | null;
    platform: string;
    account_key: string;
    display_name: string;
    status: string;
    configured: boolean;
    credentials_ref: string;
    capabilities: string[];
    last_checked_at: string | null;
    source: string;
  }>;
  suppliers: Array<{
    id: number | null;
    supplier_id: number | null;
    code: string;
    name: string;
    account_key: string;
    status: string;
    configured: boolean;
    connection_status: string;
    capabilities: string[];
    last_checked_at: string | null;
    source: string;
  }>;
};

export type AIActionProposal = {
  id: number;
  proposal_key: string;
  source: string;
  title: string;
  summary: string;
  action_type: string;
  payload: Record<string, unknown>;
  evidence: Record<string, unknown>;
  risk_level: string;
  status: string;
  created_at: string;
  approval_id?: number;
  approval_status?: string;
  approval_error?: string;
};

export type AIOperationsBoard = {
  providers: {
    claude_configured: boolean;
    openai_configured: boolean;
    image_ai_enabled: boolean;
  };
  metrics: {
    insights: number;
    critical: number;
    warnings: number;
    proposals: number;
    pending_approvals: number;
    failed_tasks: number;
  };
  insights: Array<{
    severity: string;
    code: string;
    title: string;
    detail: string;
    count: number;
  }>;
  proposals: AIActionProposal[];
  snapshot: {
    inventory: Record<string, number>;
    pricing: Record<string, number>;
    settlement: Record<string, number>;
  };
};


export type RoadmapBoard = {
  overall_percent: number;
  updated_at: string;
  completed_phases: number;
  phase_count: number;
  phases: Array<{
    key: string;
    name: string;
    weight: number;
    completion: number;
    status: string;
    done: string[];
    remaining: string[];
  }>;
  next_tasks: Array<{ phase: string; task: string }>;
  note: string;
};


export type AgentQueryResult = {
  ok: boolean;
  intent: string;
  query: string;
  answer: string;
  rows: Array<Record<string, unknown>>;
  proposals: AIActionProposal[];
  requires_approval: boolean;
  grounded_on: string[];
  conversation_id: string;
  planner: {
    intent: string;
    provider: string;
    confidence: number;
    explanation: string;
    used_context: boolean;
    requested_limit: number | null;
    fallback_reason: string;
  };
  history: Array<{
    role: string;
    content: string;
    intent: string;
  }>;
};


export type ApprovalRow = {
  id: number;
  action_type: string;
  entity_type: string;
  entity_id: string;
  summary: string;
  risk_level: string;
  status: string;
  requested_by: string;
  decided_by: string;
  requested_at: string;
  decided_at: string | null;
  expires_at: string | null;
  correlation_id?: string;
  proposal_source?: string;
  confidence_score: number | null;
  expected_benefit_bps: number;
  priority_score: number | null;
};


export type OperationsBriefing = {
  ok: boolean;
  tenant_id: number;
  generated_at: string;
  status: "healthy" | "attention" | "critical";
  critical_count: number;
  warning_count: number;
  attention_category_count: number;
  cards: Array<{
    code: string;
    severity: "ok" | "warning" | "critical";
    count: number;
    title: string;
    message: string;
    href: string;
  }>;
  attention: Array<{
    code: string;
    severity: "warning" | "critical";
    count: number;
    title: string;
    message: string;
    href: string;
  }>;
  blocked_actions: Array<{
    action_type: string;
    reasons: string[];
    evidence: Record<string, unknown>;
  }>;
  guardrail_policy: Record<string, number>;
};


export type RuntimeHealth = {
  ok: boolean;
  ready: boolean;
  status: string;
  checked_at: string;
  database: {
    status: string;
    dialect?: string;
    database?: string;
    server_version?: string;
    reason?: string;
  };
  redis: { status: string; error?: string };
  rq: {
    status: string;
    worker_count: number;
    worker_names: string[];
    queues: Record<string, {
      status: string;
      queued: number;
      started: number;
      failed_registry: number;
      workers: number;
      reason: string;
    }>;
  };
  tasks: {
    status: string;
    active: number;
    stale_queued: number;
    stale_running: number;
    failed_24h: number;
    orphaned_24h: number;
    requires_operator_attention?: boolean;
    reason: string;
  };
  configuration: {
    status: string;
    checks: Record<string, boolean>;
    missing_or_invalid: string[];
    critical_missing: string[];
  };
};

export type SafeTaskRecoveryResult = {
  ok: boolean;
  tenant_id: number;
  reconciled: number;
  reconciled_task_ids: number[];
  orphaned: number;
  orphaned_task_ids: number[];
  failed: number;
  failed_task_ids: number[];
  kept_active: number[];
};


export type AuthMe = {
  tenant_id: number;
  user_id: number | null;
  email: string;
  display_name: string;
  role: string;
  local_fallback: boolean;
};

export type AuthLoginResult = {
  ok: boolean;
  session_token: string;
  expires_at: string;
  actor: {
    tenant_id: number;
    tenant_slug: string;
    user_id: number;
    email: string;
    display_name: string;
    role: string;
    permissions: string[];
  };
};

export type UserRow = {
  id: number;
  email: string;
  display_name: string;
  role: string;
  status: string;
  last_login_at: string | null;
  created_at: string;
};


export type ObservabilityStatus = {
  service_name: string;
  sentry_enabled: boolean;
  sentry_traces_sample_rate: number;
  otel_enabled: boolean;
  otel_requested: boolean;
  otel_endpoint_configured: boolean;
  request_id_enabled: boolean;
  send_default_pii: boolean;
};


export type ReleaseReadiness = {
  tenant_id: number;
  strict: boolean;
  environment: string;
  ready_for_production: boolean;
  summary: {
    total: number;
    passed: number;
    warnings: number;
    blockers: number;
  };
  checks: Array<{
    key: string;
    label: string;
    status: "pass" | "warn" | "fail";
    blocking: boolean;
    detail: string;
    remediation: string;
  }>;
  blocker_keys: string[];
};


export type ProductDetail = {
  product: {
    id: number;
    sku: string;
    name: string;
    brand: string;
    category: string;
    origin: string;
    material: string;
    status: string;
    product_type: string;
    fulfillment_mode: FulfillmentMode;
    created_at: string;
    updated_at: string;
  };
  variants: Array<{
    id: number;
    sku: string;
    option_key: string;
    barcode: string;
    status: string;
    fulfillment_unit_cost_krw: number | null;
    fulfillment_shipping_cost_krw: number | null;
    fulfillment_stock_qty: number | null;
    fulfillment_reserved_qty: number;
    fulfillment_unit_cost_known: boolean;
    fulfillment_shipping_cost_known: boolean;
    fulfillment_stock_known: boolean;
    fulfillment_lead_time_days: number;
  }>;
  offers: Array<{
    id: number;
    supplier_id: number;
    supplier_code: string;
    supplier_name: string;
    supplier_product_id: string;
    supplier_variant_id: string;
    supply_price_krw: number;
    shipping_fee_krw: number;
    stock_qty: number | null;
    status: string;
    last_synced_at: string | null;
  }>;
  listings: Array<{
    id: number;
    platform: string;
    account_key: string;
    external_product_id: string;
    status: string;
    sale_price_krw: number;
    title: string;
    error: string;
    last_synced_at: string | null;
  }>;
  transitions: Array<{
    id: number;
    from_state: string;
    to_state: string;
    reason: string;
    actor: string;
    created_at: string;
  }>;
};

export type OrderDetail = {
  order: {
    id: number;
    platform: string;
    account_key: string;
    external_order_id: string;
    status: string;
    buyer_name: string;
    receiver_name: string;
    receiver_phone: string;
    shipping_address: string;
    shipping_message: string;
    ordered_at: string;
    created_at: string;
    updated_at: string;
  };
  items: Array<{
    id: number;
    external_item_id: string;
    product_id: number | null;
    variant_id: number | null;
    listing_id: number | null;
    listing_variant_id: number | null;
    supplier_offer_id: number | null;
    fulfillment_mode: FulfillmentMode;
    product_name: string;
    quantity: number;
    unit_sale_price_krw: number;
    amount_krw: number;
    status: string;
    exception_code: string;
    mapping_score: number;
    mapping_ready: boolean;
    mapping_issues: string[];
    shipment_hold: boolean;
    hold_reason: string;
    claim_blocked: boolean;
    shipment_deadline: string | null;
    fulfillment: null | {
      id: number;
      supplier_code: string;
      supplier_order_id: string;
      fulfillment_mode: FulfillmentMode;
      status: string;
      supply_cost_krw: number;
      shipping_cost_krw: number;
      supply_cost_known: boolean;
      shipping_cost_known: boolean;
      delivery_company: string;
      tracking_number: string;
      invoice_registered: boolean;
    };
    settlement: null | {
      status: string;
      gross_revenue_krw: number;
      total_cost_krw: number;
      net_profit_krw: number;
    };
  }>;
  claims: Array<{
    id: number;
    external_claim_id: string;
    external_item_id: string;
    claim_type: string;
    status: string;
    raw_status: string;
    reason: string;
    resolved_at: string | null;
    updated_at: string;
  }>;
  transitions: Array<{
    id: number;
    entity_type: string;
    entity_id: string;
    from_state: string;
    to_state: string;
    reason: string;
    actor: string;
    created_at: string;
  }>;
};



export type SourcingProviderStatus = {
  naver_datalab: {
    configured: boolean;
    provider: string;
    metric: string;
  };
  naver_searchads: {
    configured: boolean;
    provider: string;
    metric: string;
  };
  suppliers: Array<{
    supplier_id: string;
    display_name: string;
    available: boolean;
  }>;
  suppliers_configured: number;
};

export type SourcingSearchResult = {
  ok: boolean;
  keyword: string;
  providers: SourcingProviderStatus;
  datalab: {
    available: boolean;
    configured: boolean;
    source: string;
    reason?: string;
    start_date?: string;
    end_date?: string;
    time_unit?: string;
    peak?: number;
    latest?: number;
    recent_average?: number;
    momentum?: number;
    series: Array<{ period: string; ratio: number }>;
  };
  keyword_tool: {
    available: boolean;
    configured: boolean;
    source: string;
    reason?: string;
    monthly_pc: number;
    monthly_mobile: number;
    monthly_total: number;
    competition?: string;
    related: Array<{
      keyword: string;
      monthly_pc: number;
      monthly_mobile: number;
      monthly_total: number;
      competition: string;
      monthly_avg_pc_clicks: number;
      monthly_avg_mobile_clicks: number;
    }>;
  };
  score: {
    score: number;
    volume_score: number;
    trend_score: number;
    momentum_score: number;
    supply_score: number;
    competition_score: number;
    method: string;
  };
  items: Array<{
    supplier_id: string;
    supplier_name: string;
    source_id: string;
    source_url: string;
    name: string;
    supply_price: number;
    shipping_fee: number;
    stock: number;
    moq: number;
    lead_time_days: number;
    category: string;
    brand: string;
    origin: string;
    image_url: string;
    image_count: number;
    detail_image_count: number;
    suggested_sale_price: number;
    sourcing_score: number;
  }>;
  count: number;
  measurement_note: {
    datalab: string;
    keyword_tool: string;
    purpose: string;
  };
  marketplace_mutations_performed: number;
  supplier_mutations_performed: number;
};

export type SourcingImportResult = {
  status: string;
  os_product_id?: number;
  os_status?: string;
  name?: string;
  sku?: string;
  error?: string;
};

export type OperatingFlow = {
  progress: number;
  completed_required: number;
  required_total: number;
  connections: {
    ready: boolean;
    checks: Record<string, boolean>;
    sales_ready?: boolean;
    supplier_ready?: boolean;
    error?: string;
  };
  counts: Record<string, number>;
  stages: Array<{
    order: number;
    key: string;
    title: string;
    description: string;
    page: string;
    optional: boolean;
    safe_auto: boolean;
    approval_required: boolean;
    done: boolean;
    state: string;
  }>;
  next_stage: null | {
    order: number;
    key: string;
    title: string;
    description: string;
    optional: boolean;
    safe_auto: boolean;
    approval_required: boolean;
    done?: boolean;
    state?: string;
  };
};


export type GrowthBoard = {
  ok: boolean;
  product_link: null | {
    os_product_id: number;
    legacy_product_id: number;
    sku: string;
    name: string;
  };
  metrics: {
    workflows: number;
    drafts: number;
    scheduled: number;
    published: number;
    attributed_orders: number;
    attributed_revenue: number;
  };
  profit: {
    total_net_profit: number;
    total_revenue: number;
    total_clicks: number;
    total_orders: number;
  };
  workflows: Array<{
    id: number;
    product_id: number;
    campaign_key: string;
    status: string;
    target_platform?: string;
    destination_url?: string;
    cta_keyword?: string;
    threads_angle?: string;
    threads_tone?: string;
    product?: {
      id: number;
      sku: string;
      name: string;
      category: string;
      brand: string;
      sell_price: number;
      supply_price: number;
      images: string[];
      detail_images: string[];
      detail_html: string;
      status: string;
    } | null;
    detail?: { ready: boolean };
    drafts?: Array<{ id: number; body: string; angle: string; score: number; status: string; target_url: string }>;
    schedules?: Array<Record<string, unknown>>;
    tracking?: { ready: boolean; public: boolean; url: string };
    performance?: { published_posts: number; attributed_orders: number; attributed_revenue: number };
    profit?: { clicks: number; orders: number; revenue: number; net_profit: number };
    director_plan?: Record<string, unknown> | null;
    error?: string;
  }>;
};

export type GrowthWorkflowCreateResult = {
  ok: boolean;
  os_product_id: number;
  legacy_product_id: number;
  workflow: GrowthBoard["workflows"][number];
};


export type SeoBoard = {
  ok: boolean;
  capabilities: {
    coupang: { read: string[]; write: string[]; locked: string[] };
    smartstore: { read: string[]; write: string[]; locked: string[] };
    not_public: string[];
  };
  metrics: {
    audits: number;
    critical: number;
    sales_protected: number;
    grade_s: number;
    grade_a: number;
  };
  items: Array<{
    id: number;
    batch_id: string;
    product_id: number;
    legacy_product_id: number;
    os_product_id: number | null;
    sku: string;
    os_product_name: string;
    listing_id: number;
    platform: string;
    platform_product_id: string;
    product_name: string;
    quality_score: number;
    proposed_score: number;
    opportunity_score: number;
    priority_grade: string;
    classification: string;
    classification_label: string;
    issue_count: number;
    critical_count: number;
    warning_count: number;
    recent_orders: number;
    sales_protected: boolean;
    current: Record<string, unknown>;
    proposed: Record<string, unknown>;
    issues: Array<{
      code: string;
      area: string;
      severity: string;
      title: string;
      reason: string;
      field: string;
      auto_applicable: boolean;
      locked: boolean;
    }>;
    data_sources: Record<string, unknown>;
    limitations: string[];
    status: string;
    error: string;
    analyzed_at: string;
  }>;
  marketplace_mutations_performed: number;
};

export type TaskReceipt = {
  ok: boolean;
  task_id: number;
  status: string;
  task_type?: string;
  queue?: string;
  reused?: boolean;
  error?: string;
};


export type ImageStudioHealth = {
  ok: boolean;
  ready: boolean;
  webui: {
    ok: boolean;
    base_url?: string;
    model?: string;
    checkpoints?: string[];
    samplers?: string[];
    schedulers?: string[];
    upscalers?: string[];
    adetailer_available?: boolean;
    error?: string;
  };
  queue: {
    ok: boolean;
    workers?: number;
    queued?: number;
    started?: number;
    error?: string;
  };
  active_generation: ImageGeneration | null;
  progress: Record<string, unknown>;
};

export type ImageStudioCatalog = {
  presets: Record<string, unknown>;
  mapping_stats: Record<string, number>;
  options: Record<string, string[]>;
  webui: ImageStudioHealth["webui"];
};

export type BodyProfileCatalog = {
  profiles: string[];
  profile_defaults: Record<string, Record<string, string>>;
  reference_rows: Array<Record<string, unknown>>;
  options: Record<string, string[]>;
  notes: string[];
};

export type ImageGeneration = {
  id: number;
  status: string;
  preset?: string;
  gender?: string;
  age?: string;
  image_count: number;
  actual_seed?: number | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  error?: string;
  images?: Array<{ index: number; url: string }>;
  [key: string]: unknown;
};

export type ImageGenerationList = {
  items: ImageGeneration[];
  count: number;
};

export type ThreadsOauthStatus = {
  configured?: boolean;
  connected?: boolean;
  username?: string;
  user_id?: string;
  expires_at?: string;
  error?: string;
  [key: string]: unknown;
};

export type ThreadsComment = {
  id: number;
  username: string;
  text: string;
  intent: string;
  purchase_intent: number;
  requires_human: boolean;
  processed: boolean;
  received_at: string;
};

export type ThreadsLead = {
  id: number;
  username: string;
  text: string;
  intent: string;
  purchase_intent: number;
  requires_human: boolean;
};

export type ThreadsSchedule = {
  id: number;
  product_id: number;
  content: string;
  campaign_key: string;
  media_type: string;
  media_url: string;
  scheduled_at_utc: string;
  status: string;
  threads_post_id: string;
  error: string;
};

export type ThreadsAttribution = {
  summary: Record<string, number>;
  items: Array<{
    id: number;
    platform: string;
    platform_order_id: string;
    product_id: number;
    campaign_key: string;
    type: string;
    confidence: number;
    order_amount: number;
    reason: string;
    attributed_at: string;
  }>;
};
