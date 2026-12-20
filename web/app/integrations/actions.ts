"use server";

import { redirect } from "next/navigation";
import { commerceWrite } from "@/lib/api";

export async function checkSupplierApi(formData: FormData) {
  const code = String(formData.get("supplier") ?? "");
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<{ ok: boolean; message: string }>(
      "/suppliers/" + encodeURIComponent(code) + "/probe",
      {},
    );
    params.set(result.ok ? "notice" : "error", result.message);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "API 확인에 실패했습니다.");
  }
  redirect("/settings/integrations?" + params.toString());
}

export async function syncLinkedSuppliers() {
  const params = new URLSearchParams();
  try {
    const result = await commerceWrite<{ ok: boolean; error?: string }>("/suppliers/sync-linked", {
      limit: 500,
      create_failover_proposals: false,
    });
    if (!result.ok) throw new Error(result.error || "상품 정보 갱신을 예약하지 못했습니다.");
    params.set("notice", "공급처 상품 정보 갱신을 예약했습니다. 작업 화면에서 처리 결과를 확인할 수 있습니다.");
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "정보 갱신을 예약하지 못했습니다.");
  }
  redirect("/settings/integrations?" + params.toString());
}

export async function saveIntegrationSettings(formData: FormData) {
  const code = String(formData.get("code") ?? "");
  const values = Object.fromEntries(
    Array.from(formData.entries())
      .filter(([key, value]) => key.startsWith("setting.") && typeof value === "string" && value.trim())
      .map(([key, value]) => [key.slice("setting.".length), value]),
  );
  const params = new URLSearchParams({ profile: code });
  try {
    await commerceWrite("/integrations/settings/" + encodeURIComponent(code), { values }, "PUT");
    params.set("notice", "연동 설정을 저장했습니다.");
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "연동 설정을 저장하지 못했습니다.");
  }
  redirect("/settings/integrations?" + params.toString() + "#api-settings");
}

export async function checkMarketplaceApi(formData: FormData) {
  const code = String(formData.get("code") ?? "");
  const params = new URLSearchParams({ profile: code });
  try {
    const result = await commerceWrite<{ ok: boolean; message: string }>(
      "/integrations/marketplaces/" + encodeURIComponent(code) + "/probe",
      {},
    );
    params.set(result.ok ? "notice" : "error", result.message);
  } catch (error) {
    params.set("error", error instanceof Error ? error.message.slice(0, 300) : "주문 API를 확인하지 못했습니다.");
  }
  redirect("/settings/integrations?" + params.toString() + "#api-settings");
}
