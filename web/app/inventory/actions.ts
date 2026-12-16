"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type PolicyResult = {
  ok: boolean;
  selected_products: number;
  updated: number;
  updated_product_ids: number[];
  missing: number;
  missing_product_ids: number[];
  marketplace_mutations_performed: number;
};

type ProposalResult = {
  ok: boolean;
  selected_products: number;
  eligible_products: number;
  proposal_count: number;
  proposal_ids: number[];
  approval_ids: number[];
  skipped_products: number;
  variant_restore_blocked: number;
  marketplace_mutations_performed: number;
};

function ids(formData: FormData) {
  return Array.from(
    new Set(
      formData
        .getAll("product_ids")
        .map((value) => Number(value))
        .filter((value) => Number.isFinite(value) && value > 0),
    ),
  );
}

function optionalInt(formData: FormData, name: string) {
  const raw = String(formData.get(name) ?? "").trim();
  if (!raw) return null;
  const value = Number(raw.replaceAll(",", ""));
  return Number.isFinite(value) ? Math.trunc(value) : null;
}

function optionalBoolean(formData: FormData, name: string) {
  const raw = String(formData.get(name) ?? "unchanged");
  if (raw === "true") return true;
  if (raw === "false") return false;
  return null;
}

function safeReturnTo(value: FormDataEntryValue | null) {
  const raw = String(value ?? "");
  return raw.startsWith("/inventory") ? raw : "/inventory";
}

function withMessage(path: string, key: "notice" | "error", message: string) {
  const separator = path.includes("?") ? "&" : "?";
  return path + separator + key + "=" + encodeURIComponent(message);
}

export async function saveInventoryPolicies(formData: FormData) {
  const productIds = ids(formData);
  const returnTo = safeReturnTo(formData.get("return_to"));
  if (!productIds.length) {
    redirect(withMessage(returnTo, "error", "재고 정책을 적용할 상품을 선택해주세요."));
  }

  const safetyStock = optionalInt(formData, "safety_stock");
  const reservedQty = optionalInt(formData, "reserved_qty");
  const autoSoldout = optionalBoolean(formData, "auto_soldout");
  const sellable = optionalBoolean(formData, "sellable");
  const noteRaw = String(formData.get("note") ?? "").trim();
  const note = noteRaw || null;

  if (
    safetyStock === null &&
    reservedQty === null &&
    autoSoldout === null &&
    sellable === null &&
    note === null
  ) {
    redirect(withMessage(returnTo, "error", "변경할 재고 정책 값을 하나 이상 입력해주세요."));
  }

  let result: PolicyResult;
  try {
    result = await commerceWrite<PolicyResult>("/inventory/bulk/policies", {
      product_ids: productIds,
      safety_stock: safetyStock,
      reserved_qty: reservedQty,
      auto_soldout: autoSoldout,
      sellable,
      note,
    });
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "재고 정책 저장에 실패했습니다.";
    redirect(withMessage(returnTo, "error", message.slice(0, 300)));
  }

  redirect(
    withMessage(
      returnTo,
      "notice",
      "선택 " +
        result.selected_products +
        "개 중 " +
        result.updated +
        "개 재고 정책을 저장했습니다. 외부 마켓 변경은 0건입니다.",
    ),
  );
}

export async function createInventoryStockProposals(formData: FormData) {
  const productIds = ids(formData);
  const returnTo = safeReturnTo(formData.get("return_to"));
  if (!productIds.length) {
    redirect(withMessage(returnTo, "error", "재고 변경안을 만들 상품을 선택해주세요."));
  }

  let result: ProposalResult;
  try {
    result = await commerceWrite<ProposalResult>(
      "/inventory/bulk/stock-proposals",
      { product_ids: productIds },
    );
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "재고 변경 Proposal 생성에 실패했습니다.";
    redirect(withMessage(returnTo, "error", message.slice(0, 300)));
  }

  if (!result.proposal_count) {
    const extra = result.variant_restore_blocked
      ? " 다옵션 복구 " +
        result.variant_restore_blocked +
        "건은 옵션별 재고 근거가 없어 차단했습니다."
      : "";
    redirect(
      withMessage(
        returnTo,
        "notice",
        "선택 " +
          result.selected_products +
          "개 중 승인 요청 가능한 재고 변경이 없습니다." +
          extra,
      ),
    );
  }

  redirect(
    "/approvals?notice=" +
      encodeURIComponent(
        "재고 변경 Proposal " +
          result.proposal_count +
          "건을 생성했습니다. 승인 전 외부 재고 변경은 0건입니다.",
      ),
  );
}
