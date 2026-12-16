"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type ImportResult = {
  status: string;
  os_product_id?: number;
  name?: string;
  error?: string;
};

export async function importSourcingCandidate(formData: FormData) {
  const source = String(formData.get("source") ?? "").trim();
  const sourceId = String(formData.get("source_id") ?? "").trim();
  const keyword = String(formData.get("keyword") ?? "").trim();
  const sellPrice = Number(formData.get("sell_price") ?? 0);
  const aiEnhance = String(formData.get("ai_enhance") ?? "true") !== "false";

  if (!source || !sourceId || !Number.isFinite(sellPrice) || sellPrice <= 0) {
    redirect("/sourcing?error=" + encodeURIComponent("공급처 상품과 초기 판매가를 확인해주세요."));
  }

  let result: ImportResult;
  try {
    result = await commerceWrite<ImportResult>("/sourcing/import", {
      source,
      source_id: sourceId,
      sell_price: sellPrice,
      ai_enhance: aiEnhance,
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "상품 가져오기에 실패했습니다.";
    redirect(
      "/sourcing?keyword=" +
        encodeURIComponent(keyword) +
        "&error=" +
        encodeURIComponent(message.slice(0, 300)),
    );
  }

  if (!result.os_product_id) {
    redirect(
      "/sourcing?keyword=" +
        encodeURIComponent(keyword) +
        "&error=" +
        encodeURIComponent(result.error || "통합 상품 연결에 실패했습니다."),
    );
  }

  revalidatePath("/products");
  revalidatePath("/products/mapping");
  revalidatePath("/pricing");
  revalidatePath("/inventory");
  redirect(
    "/products?selected=" +
      result.os_product_id +
      "&notice=" +
      encodeURIComponent(
        `상품을 통합 상품 #${result.os_product_id}로 가져왔습니다. 매핑·가격·재고 화면과 연결되었습니다.`,
      ),
  );
}
