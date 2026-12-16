"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type BulkPricingProposalResult = {
  ok: boolean;
  selected_listings: number;
  eligible_listings: number;
  proposal_count: number;
  proposal_ids: number[];
  approval_ids: number[];
  skipped_listings: number;
  marketplace_mutations_performed: number;
};

function safeReturnTo(value: FormDataEntryValue | null) {
  const raw = String(value ?? "");
  return raw.startsWith("/pricing") ? raw : "/pricing";
}

export async function createPricingPriceProposals(formData: FormData) {
  const listingIds = formData
    .getAll("listing_ids")
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);

  const returnTo = safeReturnTo(formData.get("return_to"));

  if (!listingIds.length) {
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "error=" +
        encodeURIComponent("가격 변경안을 만들 Listing을 선택해주세요."),
    );
  }

  let result: BulkPricingProposalResult;
  try {
    result = await commerceWrite<BulkPricingProposalResult>(
      "/pricing/bulk/price-proposals",
      { listing_ids: Array.from(new Set(listingIds)) },
    );
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "가격 변경안 생성에 실패했습니다.";
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "error=" +
        encodeURIComponent(message.slice(0, 300)),
    );
  }

  if (!result.proposal_count) {
    redirect(
      returnTo +
        (returnTo.includes("?") ? "&" : "?") +
        "notice=" +
        encodeURIComponent(
          `선택 ${result.selected_listings}개 중 승인 요청 가능한 Listing이 없습니다. 검증 원가와 위험도를 확인해주세요.`,
        ),
    );
  }

  redirect(
    "/approvals?notice=" +
      encodeURIComponent(
        `가격 변경 Proposal ${result.proposal_count}건을 생성했습니다. 외부 판매가는 아직 변경되지 않았습니다.`,
      ),
  );
}
