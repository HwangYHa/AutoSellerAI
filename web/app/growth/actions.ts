"use server";

import { redirect } from "next/navigation";

import {
  commerceWrite,
  sellerV3Write,
  type GrowthWorkflowCreateResult,
} from "@/lib/api";

export async function createGrowthCampaign(formData: FormData) {
  const productId = Number(formData.get("product_id") ?? 0);
  const platform = String(formData.get("target_platform") ?? "smartstore");
  const destinationUrl = String(formData.get("destination_url") ?? "").trim();
  const ctaKeyword = String(formData.get("cta_keyword") ?? "").trim();
  const angle = String(formData.get("threads_angle") ?? "problem_solution");
  const tone = String(formData.get("threads_tone") ?? "zalpa");
  let notice = "";
  let actionError = "";
  try {
    const result = await commerceWrite<GrowthWorkflowCreateResult>("/growth/workflows", {
      os_product_id: productId,
      target_platform: platform,
      destination_url: destinationUrl,
      cta_keyword: ctaKeyword,
      threads_angle: angle,
      threads_tone: tone,
    });
    notice = `캠페인 ${result.workflow.campaign_key} 생성 완료`;
  } catch (error) {
    actionError = error instanceof Error ? error.message : "캠페인 생성 실패";
  }
  growthRedirect(productId, notice, actionError);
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


function growthRedirect(productId: number, notice = "", error = "") {
  const query = new URLSearchParams();
  if (productId > 0) query.set("product_id", String(productId));
  if (notice) query.set("notice", notice);
  if (error) query.set("error", error);
  redirect(`/growth?${query.toString()}`);
}

export async function prepareThreadsDrafts(formData: FormData) {
  const workflowId = Number(formData.get("workflow_id") ?? 0);
  const productId = Number(formData.get("product_id") ?? 0);
  let notice = "";
  let actionError = "";
  try {
    const result = await sellerV3Write<{ count: number }>(
      `/product-growth/workflows/${workflowId}/threads-drafts`,
      { count: 3, force: false, create_tracking: true },
    );
    notice = `Threads 초안 ${result.count}개를 준비했습니다.`;
  } catch (error) {
    actionError = error instanceof Error ? error.message : "Threads 초안 생성 실패";
  }
  growthRedirect(productId, notice, actionError);
}

export async function generateDetailAssets(formData: FormData) {
  const workflowId = Number(formData.get("workflow_id") ?? 0);
  const productId = Number(formData.get("product_id") ?? 0);
  let notice = "";
  let actionError = "";
  try {
    await sellerV3Write(
      `/product-growth/workflows/${workflowId}/detail-generation`,
      { count: 3, reference_url: "", apply: true },
    );
    notice = "AI 상세페이지 이미지 생성 작업을 큐에 등록했습니다.";
  } catch (error) {
    actionError = error instanceof Error ? error.message : "상세 이미지 생성 실패";
  }
  growthRedirect(productId, notice, actionError);
}

export async function prepareCampaignAssets(formData: FormData) {
  const workflowId = Number(formData.get("workflow_id") ?? 0);
  const productId = Number(formData.get("product_id") ?? 0);
  let notice = "";
  let actionError = "";
  try {
    await sellerV3Write(
      `/product-growth/workflows/${workflowId}/director/prepare`,
      {
        allow_ai_content: true,
        allow_paid_detail_generation: false,
        draft_count: 3,
        force_drafts: false,
      },
    );
    notice = "AI 캠페인 디렉터가 콘텐츠·추적 준비를 갱신했습니다.";
  } catch (error) {
    actionError = error instanceof Error ? error.message : "캠페인 준비 실패";
  }
  growthRedirect(productId, notice, actionError);
}
