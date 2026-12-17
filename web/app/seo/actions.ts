"use server";

import { redirect } from "next/navigation";

import { commerceWrite, type TaskReceipt } from "@/lib/api";

function productIds(formData: FormData) {
  return formData
    .getAll("product_ids")
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);
}

function platforms(formData: FormData) {
  const values = formData.getAll("platforms").map((value) => String(value));
  return values.length ? values : ["coupang", "smartstore"];
}

export async function runSeoAudit(formData: FormData) {
  const ids = productIds(formData);
  const selectedProduct = Number(formData.get("selected_product") ?? 0);
  const deep = String(formData.get("deep") ?? "1") !== "0";
  try {
    const result = await commerceWrite<TaskReceipt>("/seo/audit", {
      product_ids: ids,
      platforms: platforms(formData),
      deep,
    });
    const suffix = selectedProduct > 0 ? `&product_id=${selectedProduct}` : "";
    redirect(
      `/seo?notice=${encodeURIComponent(`SEO 진단 작업 #${result.task_id}을 등록했습니다.`)}${suffix}`,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "SEO 진단 작업 등록 실패";
    const suffix = selectedProduct > 0 ? `&product_id=${selectedProduct}` : "";
    redirect(`/seo?error=${encodeURIComponent(message)}${suffix}`);
  }
}

export async function syncSeoCatalog(formData: FormData) {
  try {
    const result = await commerceWrite<TaskReceipt>("/seo/sync-catalog", {
      platforms: platforms(formData),
    });
    redirect(
      `/seo?notice=${encodeURIComponent(`판매채널 읽기 전용 동기화 작업 #${result.task_id}을 등록했습니다.`)}`,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "판매채널 동기화 작업 등록 실패";
    redirect(`/seo?error=${encodeURIComponent(message)}`);
  }
}