"use server";

import { revalidatePath } from "next/cache";
import { commerceWrite } from "@/lib/api";

export async function validateAllIntegrations() {
  await commerceWrite("/integrations/validate", {
    marketplaces: null,
    suppliers: null,
  });
  revalidatePath("/integrations");
  revalidatePath("/release");
  revalidatePath("/onboarding");
}

export async function validateSupplier(formData: FormData) {
  const code = String(formData.get("supplier_code") || "").trim().toLowerCase();
  if (!code) throw new Error("공급처 코드가 필요합니다.");
  await commerceWrite("/integrations/validate", {
    marketplaces: [],
    suppliers: [code],
  });
  revalidatePath("/integrations");
}

export async function validateMarketplace(formData: FormData) {
  const platform = String(formData.get("platform") || "").trim().toLowerCase();
  if (!platform) throw new Error("판매채널 코드가 필요합니다.");
  await commerceWrite("/integrations/validate", {
    marketplaces: [platform],
    suppliers: [],
  });
  revalidatePath("/integrations");
}
