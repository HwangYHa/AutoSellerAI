import { NextResponse } from "next/server";

const sellerBase =
  process.env.SELLER_API_INTERNAL_URL?.replace(/\/$/, "") ??
  "http://seller-api:8001";

export async function GET(
  _request: Request,
  context: { params: Promise<{ generationId: string; imageIndex: string }> },
) {
  const { generationId, imageIndex } = await context.params;
  const headers: Record<string, string> = {};
  const token = process.env.SELLER_API_TOKEN ?? "";
  if (token) headers.Authorization = `Bearer ${token}`;

  const response = await fetch(
    `${sellerBase}/api/v3/image-studio/generations/${encodeURIComponent(generationId)}/images/${encodeURIComponent(imageIndex)}`,
    { headers, cache: "no-store" },
  );
  if (!response.ok) {
    return NextResponse.json(
      { error: "생성 이미지를 불러올 수 없습니다." },
      { status: response.status },
    );
  }
  const data = await response.arrayBuffer();
  return new NextResponse(data, {
    status: 200,
    headers: {
      "Content-Type": response.headers.get("content-type") || "image/png",
      "Cache-Control": "private, no-store",
    },
  });
}
