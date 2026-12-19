import { NextResponse } from "next/server";

import { sellerApiBaseUrl } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  try {
    const response = await fetch(`${sellerApiBaseUrl}/health/console`, {
      cache: "no-store",
      signal: AbortSignal.timeout(3_000),
    });
    if (response.ok && (await response.json()).order_sync_contract === 1) {
      return NextResponse.json({ status: "ok", service: "autoseller-web-console" });
    }
  } catch {}
  return NextResponse.json(
    { status: "unavailable", detail: "seller-api와 web-console의 실행 버전을 확인하세요." },
    { status: 503 },
  );
}
