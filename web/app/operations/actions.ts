"use server";

import { redirect } from "next/navigation";
import { revalidatePath } from "next/cache";
import { commerceWrite, type SafeTaskRecoveryResult } from "@/lib/api";

export async function recoverSafeTasks() {
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<SafeTaskRecoveryResult>("/operations/tasks/recover-safe", {});
    revalidatePath("/operations");
    revalidatePath("/");
    params.set("notice", `안전 작업 대조 완료: 복구 ${result.reconciled} · 실패 확인 ${result.failed} · 고아 분리 ${result.orphaned}`);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 250) : "작업 복구에 실패했습니다.");
  }
  redirect("/operations?" + params.toString());
}

export async function pruneMissingFailedRegistry() {
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<{ ok: boolean; checked: number; removed: number }>(
      "/operations/tasks/prune-missing-failed-registry", {},
    );
    revalidatePath("/operations");
    params.set(result.ok ? "notice" : "error",
      `실패 큐 ${result.checked}건 대조 · 실제 작업이 없는 참조 ${result.removed}건 정리`);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 250) : "실패 큐 정리 요청이 실패했습니다.");
  }
  redirect("/operations?" + params.toString());
}


export async function retryDeadOutbox(formData: FormData) {
  const eventId = Number(formData.get("event_id"));
  if (!Number.isFinite(eventId) || eventId <= 0) {
    throw new Error("올바른 Outbox event_id가 필요합니다.");
  }
  const params = new URLSearchParams();
  try {
    await commerceWrite(`/operations/outbox/${eventId}/retry`, {
      actor: "user", extra_attempts: 3,
    });
    revalidatePath("/operations");
    revalidatePath("/");
    params.set("notice", `아웃박스 #${eventId} 재시도를 등록했습니다.`);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 250) : "아웃박스 재시도 요청 실패");
  }
  redirect("/operations?" + params.toString());
}
