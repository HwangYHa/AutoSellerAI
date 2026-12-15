"use server";

import { redirect } from "next/navigation";

import { commerceWrite, type SupplierLinkResult } from "@/lib/api";

export async function linkSupplierCandidate(formData: FormData) {
  const productId = Number(formData.get("product_id") ?? 0);
  const supplierCode = String(formData.get("supplier_code") ?? "").trim();
  const supplierProductId = String(formData.get("supplier_product_id") ?? "").trim();
  const query = String(formData.get("query") ?? "").slice(0, 200);
  const supplier = String(formData.get("search_supplier") ?? "").slice(0, 40);

  const base = `/products/mapping/${productId}`;
  const search = new URLSearchParams();
  if (query) search.set("q", query);
  if (supplier) search.set("supplier", supplier);
  if (query || supplier) search.set("search", "1");

  if (!productId || !supplierCode || !supplierProductId) {
    search.set("error", "연결할 공급상품 정보가 올바르지 않습니다.");
    redirect(`${base}?${search.toString()}`);
  }

  let result: SupplierLinkResult;
  try {
    result = await commerceWrite<SupplierLinkResult>(
      `/product-mapping/${productId}/link`,
      {
        supplier_code: supplierCode,
        supplier_product_id: supplierProductId,
      },
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "공급상품 연결에 실패했습니다.";
    search.set("error", message.slice(0, 300));
    redirect(`${base}?${search.toString()}`);
  }

  const status = result.dropship_order_ready
    ? "발주 준비 완료"
    : "연결 완료 · 추가 검증 필요";
  search.set(
    "notice",
    `${result.supplier_code} 상품 ${result.supplier_product_id} 연결 완료 · ${status}`,
  );
  redirect(`${base}?${search.toString()}`);
}
