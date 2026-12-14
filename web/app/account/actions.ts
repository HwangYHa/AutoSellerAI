"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import { commerceWrite } from "@/lib/api";

function accountRedirect(kind: "notice" | "error", message: string): never {
  redirect("/account?" + kind + "=" + encodeURIComponent(message));
}

export async function createTenantUser(formData: FormData) {
  try {
    await commerceWrite("/users", {
      email: String(formData.get("email") ?? "").trim(),
      password: String(formData.get("password") ?? ""),
      display_name: String(formData.get("display_name") ?? "").trim(),
      role: String(formData.get("role") ?? "viewer"),
    });
    revalidatePath("/account");
  } catch (error) {
    accountRedirect("error", error instanceof Error ? error.message : "사용자 생성 실패");
  }
  accountRedirect("notice", "사용자를 생성했습니다.");
}

export async function changeTenantUserRole(formData: FormData) {
  const userId = Number(formData.get("user_id"));
  try {
    await commerceWrite("/users/" + userId + "/role", {
      role: String(formData.get("role") ?? "viewer"),
    });
    revalidatePath("/account");
  } catch (error) {
    accountRedirect("error", error instanceof Error ? error.message : "역할 변경 실패");
  }
  accountRedirect("notice", "사용자 역할을 변경했습니다.");
}

export async function changeTenantUserStatus(formData: FormData) {
  const userId = Number(formData.get("user_id"));
  try {
    await commerceWrite("/users/" + userId + "/status", {
      status: String(formData.get("status") ?? "disabled"),
    });
    revalidatePath("/account");
  } catch (error) {
    accountRedirect("error", error instanceof Error ? error.message : "상태 변경 실패");
  }
  accountRedirect("notice", "사용자 상태를 변경했습니다.");
}
