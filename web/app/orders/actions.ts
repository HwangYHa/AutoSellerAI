"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type BulkHoldResult = {
  updated: number;
  updated_ids: number[];
  blocked_by_claim: number;
  blocked_claim_item_ids: number[];
  missing: number;
};

function safeReturnTo(value: FormDataEntryValue | null) {
  const raw = String(value ?? "");
  return raw.startsWith("/orders") ? raw : "/orders";
}

async function applyBulkShipmentHold(formData: FormData, hold: boolean) {
  const itemIds = formData
    .getAll("order_item_ids")
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);
  const returnTo = safeReturnTo(formData.get("return_to"));
  const reason = String(formData.get("reason") ?? "").slice(0, 500);

  if (!itemIds.length) {
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "error=" +
        encodeURIComponent("처리할 주문을 선택해주세요."),
    );
  }

  let result: BulkHoldResult;
  try {
    result = await commerceWrite<BulkHoldResult>(
      "/orders/bulk/shipment-hold",
      {
        order_item_ids: Array.from(new Set(itemIds)),
        hold,
        reason,
      },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "일괄 배송 상태 변경에 실패했습니다.";
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "error=" +
        encodeURIComponent(message.slice(0, 300)),
    );
  }

  const action = hold ? "배송 보류" : "배송 보류 해제";
  const message =
    `${action} ${result.updated}건 완료` +
    (result.blocked_by_claim ? ` · Claim 보호 ${result.blocked_by_claim}건 유지` : "") +
    (result.missing ? ` · 미확인 ${result.missing}건` : "");

  redirect(
    returnTo +
      (returnTo.includes("?") ? "&" : "?") +
      "notice=" +
      encodeURIComponent(message),
  );
}

export async function bulkHoldOrders(formData: FormData) {
  return applyBulkShipmentHold(formData, true);
}

export async function bulkReleaseOrders(formData: FormData) {
  return applyBulkShipmentHold(formData, false);
}


type MappingReconcileResult = {
  items: number;
  listing_linked: number;
  listing_variant_linked: number;
  supplier_offer_linked: number;
  mapping_ready: number;
  mapping_exception: number;
  ambiguous: number;
};

export async function reconcileOrderMappings(formData: FormData) {
  const returnTo = safeReturnTo(formData.get("return_to"));
  let result: MappingReconcileResult;
  try {
    result = await commerceWrite<MappingReconcileResult>(
      "/orders/reconcile-mappings",
      { limit: 2000 },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "주문 매핑 재조정에 실패했습니다.";
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "error=" +
        encodeURIComponent(message.slice(0, 300)),
    );
  }

  const message =
    "안전 매핑 재조정 완료" +
    ` · 완전매핑 ${result.mapping_ready}건` +
    ` · 예외 ${result.mapping_exception}건` +
    ` · 신규 연결 ${result.listing_linked + result.listing_variant_linked + result.supplier_offer_linked}건` +
    (result.ambiguous ? ` · 애매한 후보 ${result.ambiguous}건은 자동선택 안 함` : "");

  redirect(
    returnTo +
      (returnTo.includes("?") ? "&" : "?") +
      "notice=" +
      encodeURIComponent(message),
  );
}


export async function recoverSmartStoreOrder(formData: FormData) {
  const productOrderId = String(formData.get("product_order_id") ?? "").trim();
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<{ order_id: number; new: boolean }>(
      "/orders/smartstore/recover",
      { product_order_id: productOrderId },
    );
    params.set("platform", "smartstore");
    params.set("keyword", productOrderId);
    params.set("selected", String(result.order_id));
    params.set("notice", result.new ? "스마트스토어 주문을 가져왔습니다." : "이미 수집된 주문을 찾았습니다.");
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "스마트스토어 주문을 가져오지 못했습니다.");
  }
  redirect("/orders?" + params.toString());
}


export async function collectMarketplaceOrders(formData: FormData) {
  const returnTo = safeReturnTo(formData.get("return_to"));
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<{ ok: boolean; task_id: number }>("/orders/collect", {});
    if (!result.ok) throw new Error("주문 수집을 예약하지 못했습니다. 작업 큐 상태를 확인하세요.");
    params.set("notice", `최근 24시간 주문 수집을 요청했습니다. 작업 번호 #${result.task_id}`);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "주문 수집 요청에 실패했습니다.");
  }
  redirect(returnTo + (returnTo.includes("?") ? "&" : "?") + params.toString());
}
