"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

export async function runSafeOneClick(formData: FormData) {
  const syncMarketplaces = String(formData.get("sync_marketplaces") ?? "true") !== "false";
  const refreshImages = String(formData.get("refresh_images") ?? "true") !== "false";

  try {
    const result = await commerceWrite<{
      ok: boolean;
      steps: Array<{ key: string; ok: boolean }>;
    }>("/operations/oneclick-safe", {
      sync_marketplaces: syncMarketplaces,
      refresh_images: refreshImages,
    });
    revalidatePath("/flow");
    revalidatePath("/");
    revalidatePath("/products");
    revalidatePath("/products/mapping");
    const succeeded = result.steps.filter((step) => step.ok).length;
    const failed = result.steps.length - succeeded;
    redirect(
      "/flow?notice=" +
        encodeURIComponent(
          `안전 자동 실행 완료: 성공 ${succeeded}단계${failed ? ` · 실패 ${failed}단계` : ""}. 외부 상품등록·발주는 실행하지 않았습니다.`,
        ),
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "안전 자동 실행에 실패했습니다.";
    redirect("/flow?error=" + encodeURIComponent(message.slice(0, 300)));
  }
}
