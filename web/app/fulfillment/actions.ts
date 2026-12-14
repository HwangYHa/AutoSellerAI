"use server";

import { revalidatePath } from "next/cache";
import { commerceWrite } from "@/lib/api";

function selectedIds(formData: FormData): number[] {
  return Array.from(
    new Set(
      formData
        .getAll("order_item_ids")
        .map((value) => Number(value))
        .filter((value) => Number.isFinite(value) && value > 0),
    ),
  );
}

async function applyShipmentHold(formData: FormData, hold: boolean) {
  const orderItemIds = selectedIds(formData);
  if (!orderItemIds.length) {
    return;
  }

  const reason = String(formData.get("reason") ?? "").trim();
  await commerceWrite("/orders/bulk/shipment-hold", {
    order_item_ids: orderItemIds,
    hold,
    reason: hold ? (reason || "운영자 일괄 배송 보류") : "",
  });
  revalidatePath("/fulfillment");
  revalidatePath("/orders");
}

export async function bulkHoldShipment(formData: FormData) {
  await applyShipmentHold(formData, true);
}

export async function bulkReleaseShipment(formData: FormData) {
  await applyShipmentHold(formData, false);
}
