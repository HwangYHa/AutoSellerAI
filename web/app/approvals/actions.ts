"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { commerceWrite } from "@/lib/api";

function approvalId(formData: FormData): number {
  const value = Number(formData.get("approval_id"));
  if (!Number.isFinite(value) || value <= 0) {
    throw new Error("올바른 approval_id가 필요합니다.");
  }
  return value;
}

function go(message: string, kind: "notice" | "error" = "notice"): never {
  redirect(`/approvals?${kind}=${encodeURIComponent(message)}`);
}

function refreshApprovalSurfaces() {
  revalidatePath("/approvals");
  revalidatePath("/");
  revalidatePath("/ai");
  revalidatePath("/operations");
}

export async function approveAndQueue(formData: FormData) {
  const id = approvalId(formData);
  try {
    await commerceWrite(`/approvals/${id}/decision`, {
      approve: true,
      actor: "web-console",
    });
    await commerceWrite(`/approvals/${id}/execute`, {});
    refreshApprovalSurfaces();
  } catch (error) {
    go(error instanceof Error ? error.message : "승인/Queue 처리에 실패했습니다.", "error");
  }
  go(`승인 #${id}을 완료하고 실행 Queue에 등록했습니다.`);
}

export async function queueApproved(formData: FormData) {
  const id = approvalId(formData);
  try {
    await commerceWrite(`/approvals/${id}/execute`, {});
    refreshApprovalSurfaces();
  } catch (error) {
    go(error instanceof Error ? error.message : "Queue 등록에 실패했습니다.", "error");
  }
  go(`승인 #${id}을 실행 Queue에 등록했습니다.`);
}

export async function rejectApproval(formData: FormData) {
  const id = approvalId(formData);
  try {
    await commerceWrite(`/approvals/${id}/decision`, {
      approve: false,
      actor: "web-console",
    });
    refreshApprovalSurfaces();
  } catch (error) {
    go(error instanceof Error ? error.message : "승인 거절 처리에 실패했습니다.", "error");
  }
  go(`승인 #${id}을 거절했습니다.`);
}
