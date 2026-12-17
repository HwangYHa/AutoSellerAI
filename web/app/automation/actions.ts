"use server";

import { revalidatePath } from "next/cache";
import { commerceWrite } from "@/lib/api";

function parseJsonArray(value: FormDataEntryValue | null): Array<Record<string, unknown>> {
  const raw = String(value ?? "").trim();
  if (!raw) return [];
  const parsed = JSON.parse(raw);
  if (!Array.isArray(parsed)) {
    throw new Error("JSON 값은 배열이어야 합니다.");
  }
  return parsed as Array<Record<string, unknown>>;
}

export async function createWorkflowRule(formData: FormData) {
  const ruleId = Number(formData.get("rule_id") ?? 0);
  const name = String(formData.get("name") ?? "").trim();
  const triggerType = String(formData.get("trigger_type") ?? "").trim();
  const description = String(formData.get("description") ?? "").trim();
  const riskMode = String(formData.get("risk_mode") ?? "approval");
  const priority = Number(formData.get("priority") ?? 100);

  const payload = {
    name,
    trigger_type: triggerType,
    description,
    risk_mode: riskMode,
    priority: Number.isFinite(priority) ? priority : 100,
    enabled: String(formData.get("enabled") ?? "true") === "true",
    conditions: parseJsonArray(formData.get("conditions")),
    actions: parseJsonArray(formData.get("actions")),
  };

  if (Number.isFinite(ruleId) && ruleId > 0) {
    await commerceWrite(`/automation/rules/${ruleId}`, payload, "PUT");
  } else {
    await commerceWrite("/automation/rules", payload);
  }

  revalidatePath("/automation");
}

export async function setWorkflowEnabled(formData: FormData) {
  const ruleId = Number(formData.get("rule_id"));
  const enabled = String(formData.get("enabled")) === "true";
  if (!Number.isFinite(ruleId) || ruleId <= 0) {
    throw new Error("올바른 Workflow rule_id가 필요합니다.");
  }
  await commerceWrite(`/automation/rules/${ruleId}/enabled`, { enabled });
  revalidatePath("/automation");
}


async function runAutomationAction(path: string) {
  await commerceWrite(path, {});
  revalidatePath("/automation");
}

export async function syncSupplierOffers() {
  await runAutomationAction("/automation/supplier-offers/sync");
}

export async function reconcileOrderMapping() {
  await runAutomationAction("/automation/order-mapping/reconcile");
}

export async function runAdAttribution() {
  await runAutomationAction("/automation/ad-attribution/run");
}

export async function refreshLearningSignals() {
  await runAutomationAction("/automation/learning/refresh");
}
