"use server";

import { redirect } from "next/navigation";
import { commerceWrite, type TaskReceipt } from "@/lib/api";

function outcome(kind: "notice" | "error", message: string): never {
  redirect("/quick-collect?" + new URLSearchParams({ [kind]: message.slice(0, 250) }));
}

export async function collectRecentOrders(formData: FormData) {
  const hours = Number(formData.get("hours"));
  if (![24, 168, 720].includes(hours)) outcome("error", "허용된 조회 기간을 선택하세요.");
  let result: TaskReceipt;
  try {
    result = await commerceWrite<TaskReceipt>("/orders/collect", { hours });
  } catch (error) {
    outcome("error", error instanceof Error ? error.message : "주문 수집 실패");
  }
  outcome(result.ok ? "notice" : "error",
    result.ok ? `주문 동기화 작업 #${result.task_id} 등록. 자동 수집도 계속 유지됩니다.`
      : result.error || "주문 수집 요청이 거절됐습니다.");
}

export async function previewSupplierMatches(formData: FormData) {
  const n = Number(formData.get("limit"));
  const limit = [5, 10, 25].includes(n) ? n : 5;
  let result: TaskReceipt;
  try {
    result = await commerceWrite<TaskReceipt>("/product-mapping/auto-match", {
      limit, dry_run: true, start_after: null,
      supplier_codes: [], candidates_per_supplier: 3,
    });
  } catch (error) {
    outcome("error", error instanceof Error ? error.message : "미리보기 탐색 실패");
  }
  outcome(result.ok ? "notice" : "error",
    result.ok ? `공급처 읽기 전용 미리보기 #${result.task_id} 등록. 매칭은 변경하지 않습니다.`
      : result.error || "미리보기 요청이 거절됐습니다.");
}

export async function refreshLinkedSupplierFacts(formData: FormData) {
  const n = Number(formData.get("limit"));
  const limit = [20, 50, 100].includes(n) ? n : 20;
  let result: TaskReceipt;
  try {
    result = await commerceWrite<TaskReceipt>("/suppliers/sync-linked", {
      limit, create_failover_proposals: false,
    });
  } catch (error) {
    outcome("error", error instanceof Error ? error.message : "공급정보 갱신 실패");
  }
  outcome(result.ok ? "notice" : "error",
    result.ok ? `공급처 오퍼 갱신 작업 #${result.task_id} 등록. 변경 이력은 매핑센터에서 확인하세요.`
      : result.error || "갱신 작업 요청 거절");
}
