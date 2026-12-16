"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

export async function runSafeFlow() {
  try {
    await commerceWrite("/operating-flow/run-safe", {
      sync_marketplaces: true,
      refresh_images: true,
    });
    redirect("/flow?notice=" + encodeURIComponent("안전 자동 실행을 완료했습니다."));
  } catch (error) {
    const message = error instanceof Error ? error.message : "안전 작업 실행 실패";
    redirect("/flow?error=" + encodeURIComponent(message));
  }
}
