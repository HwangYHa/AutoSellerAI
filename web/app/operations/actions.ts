"use server";

import { revalidatePath } from "next/cache";
import { commerceWrite, type SafeTaskRecoveryResult } from "@/lib/api";

export async function recoverSafeTasks() {
  await commerceWrite<SafeTaskRecoveryResult>("/operations/tasks/recover-safe", {});
  revalidatePath("/operations");
  revalidatePath("/");
}


export async function retryDeadOutbox(formData: FormData) {
  const eventId = Number(formData.get("event_id"));
  if (!Number.isFinite(eventId) || eventId <= 0) {
    throw new Error("올바른 Outbox event_id가 필요합니다.");
  }
  await commerceWrite(`/operations/outbox/${eventId}/retry`, {
    actor: "user",
    extra_attempts: 3,
  });
  revalidatePath("/operations");
  revalidatePath("/");
}
