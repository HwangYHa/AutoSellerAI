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
