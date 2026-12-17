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


export async function prepareFulfillment(formData: FormData) {
  const orderItemId = Number(formData.get("order_item_id") ?? 0);
  if (!Number.isFinite(orderItemId) || orderItemId <= 0) return;

  await commerceWrite(
    `/fulfillment/order-items/${orderItemId}/prepare`,
    {},
  );
  revalidatePath("/fulfillment");
  revalidatePath("/orders");
  revalidatePath("/approvals");
}

export async function registerInternalTracking(formData: FormData) {
  const fulfillmentId = Number(formData.get("fulfillment_id") ?? 0);
  const deliveryCompany = String(formData.get("delivery_company") ?? "").trim();
  const trackingNumber = String(formData.get("tracking_number") ?? "").trim();
  if (!Number.isFinite(fulfillmentId) || fulfillmentId <= 0) return;
  if (!deliveryCompany || !trackingNumber) return;

  await commerceWrite(
    `/fulfillment/${fulfillmentId}/tracking`,
    {
      delivery_company: deliveryCompany,
      tracking_number: trackingNumber,
    },
  );
  revalidatePath("/fulfillment");
  revalidatePath("/orders");
  revalidatePath("/approvals");
  revalidatePath("/operations");
}
