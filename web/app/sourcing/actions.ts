"use server";

import { redirect } from "next/navigation";

import { commerceWrite, type SourcingImportResult } from "@/lib/api";

export async function importSourcingProduct(formData: FormData) {
  const source = String(formData.get("source") ?? "").trim();
  const sourceId = String(formData.get("source_id") ?? "").trim();
  const sellPrice = Number(formData.get("sell_price") ?? 0);
  const aiEnhance = String(formData.get("ai_enhance") ?? "1") !== "0";
  const keyword = String(formData.get("keyword") ?? "").trim();

  try {
    const result = await commerceWrite<SourcingImportResult>("/sourcing/import", {
      source,
      source_id: sourceId,
      sell_price: sellPrice,
      ai_enhance: aiEnhance,
    });
    const productId = Number(result.os_product_id ?? 0);
    if (productId > 0) {
      redirect(
        `/products?selected=${productId}&notice=${encodeURIComponent("소싱 상품을 통합 상품으로 가져왔습니다.")}`,
      );
    }
    redirect(
      `/sourcing?keyword=${encodeURIComponent(keyword)}&error=${encodeURIComponent(result.error || "상품 가져오기 결과를 확인하지 못했습니다.")}`,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "상품 가져오기 실패";
    redirect(
      `/sourcing?keyword=${encodeURIComponent(keyword)}&error=${encodeURIComponent(message)}`,
    );
  }
}
