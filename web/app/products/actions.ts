"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type BulkProposalResult = {
  ok: boolean;
  selected_products: number;
  eligible_listings: number;
  proposal_count: number;
  proposal_ids: number[];
  approval_ids: number[];
  skipped_products: number;
  marketplace_mutations_performed: number;
};

export async function createBulkPriceProposals(formData: FormData) {
  const productIds = formData
    .getAll("product_ids")
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);

  if (!productIds.length) {
    redirect("/products?error=" + encodeURIComponent("가격 변경안을 만들 상품을 선택해주세요."));
  }

  let result: BulkProposalResult;
  try {
    result = await commerceWrite<BulkProposalResult>(
      "/products/bulk/price-proposals",
      { product_ids: productIds },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "가격 변경안 생성에 실패했습니다.";
    redirect("/products?error=" + encodeURIComponent(message.slice(0, 300)));
  }

  if (!result.proposal_count) {
    redirect(
      "/products?notice=" +
        encodeURIComponent(
          `선택 ${result.selected_products}개 상품 중 현재 가격 변경이 필요한 Listing이 없습니다.`,
        ),
    );
  }

  redirect(
    "/approvals?notice=" +
      encodeURIComponent(
        `가격 변경 Proposal ${result.proposal_count}건을 생성했습니다. 외부 판매가는 아직 변경되지 않았습니다.`,
      ),
  );
}


type FulfillmentProfileResult = {
  ok: boolean;
  product_id: number;
  variant_id: number | null;
  fulfillment_mode: string;
};

function optionalNumber(formData: FormData, key: string) {
  const raw = String(formData.get(key) ?? "").trim();
  if (!raw) return null;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 ? Math.trunc(value) : null;
}

export async function saveFulfillmentProfile(formData: FormData) {
  const productId = Number(formData.get("product_id") ?? 0);
  const variantId = Number(formData.get("variant_id") ?? 0);
  const fulfillmentMode = String(formData.get("fulfillment_mode") ?? "dropship");
  const unitCostKnown = formData.get("unit_cost_known") === "on";
  const shippingCostKnown = formData.get("shipping_cost_known") === "on";
  const stockKnown = formData.get("stock_known") === "on";
  const unitCost = optionalNumber(formData, "unit_cost_krw");
  const shippingCost = optionalNumber(formData, "shipping_cost_krw");
  const stockQty = optionalNumber(formData, "stock_qty");
  const leadTimeDays = optionalNumber(formData, "lead_time_days") ?? 0;

  if (!Number.isFinite(productId) || productId <= 0) {
    redirect("/products?error=" + encodeURIComponent("상품 ID가 올바르지 않습니다."));
  }

  try {
    await commerceWrite<FulfillmentProfileResult>(
      `/products/${productId}/fulfillment-profile`,
      {
        fulfillment_mode: fulfillmentMode,
        variant_id: variantId > 0 ? variantId : null,
        unit_cost_krw: unitCost,
        shipping_cost_krw: shippingCost,
        stock_qty: stockQty,
        unit_cost_known: unitCostKnown,
        shipping_cost_known: shippingCostKnown,
        stock_known: stockKnown,
        lead_time_days: leadTimeDays,
      },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "이행 프로필 저장에 실패했습니다.";
    redirect(
      `/products?selected=${productId}&error=${encodeURIComponent(message.slice(0, 300))}`,
    );
  }

  redirect(
    `/products?selected=${productId}&notice=${encodeURIComponent("이행 방식·원가·재고 Truth를 저장했습니다.")}`,
  );
}
