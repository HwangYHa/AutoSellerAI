"use server";

import { redirect } from "next/navigation";

import {
  commerceWrite,
  type GrowthWorkflowCreateResult,
} from "@/lib/api";

export async function createGrowthCampaign(formData: FormData) {
  const productId = Number(formData.get("product_id") ?? 0);
  const platform = String(formData.get("target_platform") ?? "smartstore");
  const destinationUrl = String(formData.get("destination_url") ?? "").trim();
  const ctaKeyword = String(formData.get("cta_keyword") ?? "").trim();
  const angle = String(formData.get("threads_angle") ?? "problem_solution");
  const tone = String(formData.get("threads_tone") ?? "zalpa");

  try {
    const result = await commerceWrite<GrowthWorkflowCreateResult>("/growth/workflows", {
      os_product_id: productId,
      target_platform: platform,
      destination_url: destinationUrl,
      cta_keyword: ctaKeyword,
      threads_angle: angle,
      threads_tone: tone,
    });
    redirect(
      `/growth?product_id=${productId}&notice=${encodeURIComponent(`캠페인 ${result.workflow.campaign_key} 생성 완료`)}`,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "캠페인 생성 실패";
    redirect(
      `/growth?product_id=${productId}&error=${encodeURIComponent(message)}`,
    );
  }
}

export async function buildGrowthPlan(formData: FormData) {
  const workflowId = Number(formData.get("workflow_id") ?? 0);
  const productId = Number(formData.get("product_id") ?? 0);
  try {
    await commerceWrite(`/growth/workflows/${workflowId}/plan`, { force: true });
    redirect(
      `/growth?product_id=${productId}&notice=${encodeURIComponent("AI 캠페인 실행 계획을 갱신했습니다.")}`,
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "캠페인 계획 생성 실패";
    redirect(
      `/growth?product_id=${productId}&error=${encodeURIComponent(message)}`,
    );
  }
}
