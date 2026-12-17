"use server";

import { redirect } from "next/navigation";
import { socialGet, socialWrite } from "@/lib/api";

export async function connectThreads() {
  const result = await socialGet<{ authorization_url: string }>("/api/v1/threads/oauth/start");
  redirect(result.authorization_url);
}

export async function refreshThreadsToken() {
  let notice = "";
  let error = "";
  try {
    await socialWrite("/api/v1/threads/oauth/refresh", {});
    notice = "Threads 토큰을 갱신했습니다.";
  } catch (exc) {
    error = exc instanceof Error ? exc.message : "Threads 토큰 갱신 실패";
  }
  const query = new URLSearchParams();
  if (notice) query.set("notice", notice);
  if (error) query.set("error", error);
  redirect(`/threads?${query.toString()}`);
}

export async function createThreadsRule(formData: FormData) {
  let notice = "";
  let error = "";
  try {
    await socialWrite("/api/v1/threads/rules", {
      keyword: String(formData.get("keyword") ?? "").trim(),
      reply_template: String(formData.get("reply_template") ?? "").trim(),
      priority: Number(formData.get("priority") ?? 100),
      enabled: true,
    });
    notice = "댓글 자동화 규칙을 저장했습니다.";
  } catch (exc) {
    error = exc instanceof Error ? exc.message : "자동화 규칙 저장 실패";
  }
  const query = new URLSearchParams();
  if (notice) query.set("notice", notice);
  if (error) query.set("error", error);
  redirect(`/threads?${query.toString()}`);
}

export async function runThreadsAttribution() {
  let notice = "";
  let error = "";
  try {
    await socialWrite("/api/v1/attribution/run?window_hours=72", {});
    notice = "최근 72시간 주문 귀속을 다시 계산했습니다.";
  } catch (exc) {
    error = exc instanceof Error ? exc.message : "주문 귀속 계산 실패";
  }
  const query = new URLSearchParams();
  if (notice) query.set("notice", notice);
  if (error) query.set("error", error);
  redirect(`/threads?${query.toString()}`);
}