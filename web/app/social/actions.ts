"use server";

import { redirect } from "next/navigation";
import { commerceWrite } from "@/lib/api";

export async function saveThreadsRule(formData: FormData) {
  const keyword = String(formData.get("keyword") ?? "").trim();
  const replyTemplate = String(formData.get("reply_template") ?? "").trim();
  const priority = Number(formData.get("priority") ?? 100);
  const enabled = String(formData.get("enabled") ?? "1") !== "0";
  try {
    await commerceWrite("/social/rules", {
      keyword,
      reply_template: replyTemplate,
      priority,
      enabled,
    });
    redirect("/social?view=automation&notice=" + encodeURIComponent("자동화 규칙을 저장했습니다."));
  } catch (error) {
    const message = error instanceof Error ? error.message : "자동화 규칙 저장 실패";
    redirect("/social?view=automation&error=" + encodeURIComponent(message));
  }
}
