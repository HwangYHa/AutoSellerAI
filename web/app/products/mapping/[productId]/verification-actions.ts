"use server";

import { redirect } from "next/navigation";

import { commerceWrite, type SupplierOfferVerificationResult } from "@/lib/api";

function parseOptionalInt(value: FormDataEntryValue | null) {
  const raw = String(value ?? "").trim();
  if (!raw) return null;
  const parsed = Number(raw.replaceAll(",", ""));
  return Number.isFinite(parsed) ? Math.trunc(parsed) : null;
}

function checked(formData: FormData, name: string) {
  return formData.get(name) === "on";
}

export async function saveSupplierOfferVerification(formData: FormData) {
  const productId = Number(formData.get("product_id") ?? 0);
  const offerId = Number(formData.get("offer_id") ?? 0);
  const query = String(formData.get("query") ?? "").slice(0, 200);
  const supplier = String(formData.get("search_supplier") ?? "").slice(0, 40);
  const searchActive = String(formData.get("search_active") ?? "") === "1";

  const params = new URLSearchParams();
  if (query) params.set("q", query);
  if (supplier) params.set("supplier", supplier);
  if (searchActive) params.set("search", "1");
  const base = `/products/mapping/${productId}`;

  if (!productId || !offerId) {
    params.set("error", "검증할 공급 Offer 정보가 올바르지 않습니다.");
    redirect(`${base}?${params.toString()}`);
  }

  let result: SupplierOfferVerificationResult;
  try {
    result = await commerceWrite<SupplierOfferVerificationResult>(
      `/product-mapping/${productId}/offers/${offerId}/verify`,
      {
        supply_price_krw: parseOptionalInt(formData.get("supply_price_krw")),
        shipping_fee_krw: parseOptionalInt(formData.get("shipping_fee_krw")),
        stock_qty: parseOptionalInt(formData.get("stock_qty")),
        moq: parseOptionalInt(formData.get("moq")),
        price_known: checked(formData, "price_known"),
        shipping_fee_known: checked(formData, "shipping_fee_known"),
        stock_known: checked(formData, "stock_known"),
        moq_known: checked(formData, "moq_known"),
        variant_identity_verified: checked(formData, "variant_identity_verified"),
        online_sale_allowed_known: checked(formData, "online_sale_allowed_known"),
        online_sale_allowed: checked(formData, "online_sale_allowed"),
        authenticity_evidence_known: checked(formData, "authenticity_evidence_known"),
        authenticity_evidence_available: checked(formData, "authenticity_evidence_available"),
        verification_source: String(formData.get("verification_source") ?? "operator:manual"),
        note: String(formData.get("note") ?? "").slice(0, 4000),
      },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "공급정보 검증 저장에 실패했습니다.";
    params.set("error", message.slice(0, 300));
    redirect(`${base}?${params.toString()}`);
  }

  params.set(
    "notice",
    result.dropship_order_ready
      ? "공급정보 검증 완료 · 자동발주 준비 조건을 충족했습니다."
      : "검증 상태를 저장했습니다 · 아직 미검증 항목이 있어 자동발주는 차단됩니다.",
  );
  redirect(`${base}?${params.toString()}`);
}
