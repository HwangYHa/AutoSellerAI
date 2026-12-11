"use server";

import { revalidatePath } from "next/cache";
import { commerceWrite, type SafeTaskRecoveryResult } from "@/lib/api";

export async function recoverSafeTasks() {
  await commerceWrite<SafeTaskRecoveryResult>("/operations/tasks/recover-safe", {});
  revalidatePath("/operations");
  revalidatePath("/");
}
