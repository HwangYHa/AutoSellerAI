"use server";

import { redirect } from "next/navigation";

import { commerceWrite } from "@/lib/api";

type BulkProposalResult = {
  ok: boolean;
  selected_products: number;
  eligible_listings: number;
  proposal_count: number;
  proposal_ids: number[];
  approval_ids: number[];
  skipped_products: number;
  marketplace_mutations_performed: number;
};

export async function createBulkPriceProposals(formData: FormData) {
  const productIds = formData
    .getAll("product_ids")
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value) && value > 0);

  if (!productIds.length) {
    redirect("/products?error=" + encodeURIComponent("가격 변경안을 만들 상품을 선택해주세요."));
  }

  try {
    const result = await commerceWrite<BulkProposalResult>(
      "/products/bulk/price-proposals",
      { product_ids: productIds },
    );

    if (!result.proposal_count) {
      redirect(
        "/products?notice=" +
          encodeURIComponent(
            `선택 ${result.selected_products}개 상품 중 현재 가격 변경이 필요한 Listing이 없습니다.`,
          ),
      );
    }

    redirect(
      "/approvals?notice=" +
        encodeURIComponent(
          `가격 변경 Proposal ${result.proposal_count}건을 생성했습니다. 외부 판매가는 아직 변경되지 않았습니다.`,
        ),
    );
  } catch (error) {
    const message = error instanceof Error ? error.message : "가격 변경안 생성에 실패했습니다.";
    redirect("/products?error=" + encodeURIComponent(message.slice(0, 300)));
  }
}
