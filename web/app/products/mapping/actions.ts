"use server";

import { redirect } from "next/navigation";
import { commerceWrite, type TaskReceipt } from "@/lib/api";

function notice(kind: "notice" | "error", message: string): never {
  redirect("/products/mapping?" + new URLSearchParams({ [kind]: message }));
}

export async function requestSupplierAutoMatch(formData: FormData) {
  const start = Number(formData.get("start_after") ?? 0);
  const body = {
    limit: Math.max(1, Math.min(25, Number(formData.get("limit") || 10))),
    start_after: Number.isFinite(start) && start > 0 ? start : null,
    dry_run: String(formData.get("dry_run") || "1") !== "0",
  };
  let result: TaskReceipt;
  try {
    result = await commerceWrite<TaskReceipt>("/product-mapping/auto-match", body);
  } catch (error) {
    notice("error", error instanceof Error ? error.message : "공급처 탐색 요청에 실패했습니다.");
  }
  if (!result.ok) notice("error", result.error || "작업을 등록하지 못했습니다.");
  notice("notice", `공급처 ${body.dry_run ? "미리보기" : "검증 자동 연결"} 작업 등록 · #${result.task_id} · 운영 로그에서 결과를 확인하세요.`);
}

export async function saveSupplierAutomation(formData: FormData) {
  const body = {
    auto_match_enabled: String(formData.get("auto_match_enabled")) === "1",
    auto_match_interval_minutes: Number(formData.get("auto_match_interval_minutes") || 180),
    supplier_refresh_enabled: String(formData.get("supplier_refresh_enabled")) === "1",
    supplier_refresh_interval_minutes: Number(formData.get("supplier_refresh_interval_minutes") || 360),
  };
  try {
    await commerceWrite("/product-mapping/automation", body);
  } catch (error) {
    notice("error", error instanceof Error ? error.message : "스케줄 저장 실패");
  }
  notice("notice", "공급처 자동 탐색·공급정보 갱신 스케줄을 저장했습니다.");
}
