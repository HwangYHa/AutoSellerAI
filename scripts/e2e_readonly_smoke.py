"""Read-only live-stack E2E smoke for Commerce OS v4."""
from __future__ import annotations

import argparse
import json
import os
from typing import Any

import httpx


CHECKS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("/health", ("ok", "ready", "runtime")),
    ("/api/v4/meta", ("api_version", "tenant_id", "queues")),
    ("/api/v4/overview", ("metrics", "attention")),
    ("/api/v4/products?limit=3", ("items", "count", "limit")),
    ("/api/v4/orders?limit=3", ("items", "count", "limit")),
    ("/api/v4/fulfillment?limit=3", ("metrics", "items")),
    ("/api/v4/inventory?limit=3", ("metrics", "items")),
    ("/api/v4/pricing?limit=3", ("metrics", "policy", "items")),
    ("/api/v4/settlement?limit=3", ("metrics", "items")),
    ("/api/v4/automation", ("metrics", "rules", "runs")),
    ("/api/v4/integrations", ("metrics", "marketplaces", "suppliers")),
    ("/api/v4/ai/operations", ("providers", "metrics", "insights")),
    ("/api/v4/operations/runtime", ("ready", "database", "rq")),
    ("/api/v4/operations/observability", ("request_id_enabled", "send_default_pii")),
    ("/api/v4/operations/release-readiness?strict=false", ("summary", "checks", "blocker_keys")),
    ("/api/v4/roadmap", ("overall_percent", "phases", "next_tasks")),
)


def _headers() -> dict[str, str]:
    headers = {"X-AutoSeller-Tenant": str(os.getenv("AUTOSELLER_TENANT_ID", "1") or "1")}
    token = str(os.getenv("SELLER_API_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    session = str(os.getenv("AUTOSELLER_SESSION_TOKEN", "") or "").strip()
    if session:
        headers["X-AutoSeller-Session"] = session
    return headers


def run_e2e(base_url: str) -> dict[str, Any]:
    base = str(base_url).rstrip("/")
    rows: list[dict[str, Any]] = []
    with httpx.Client(timeout=15.0, headers=_headers()) as client:
        for endpoint, required_keys in CHECKS:
            response = client.get(base + endpoint)
            try:
                payload = response.json()
            except Exception:
                payload = {}
            missing = [key for key in required_keys if key not in payload]
            request_id = response.headers.get("x-request-id", "")
            ok = response.status_code == 200 and not missing and bool(request_id)
            rows.append({
                "endpoint": endpoint,
                "status_code": response.status_code,
                "request_id": request_id,
                "missing_keys": missing,
                "ok": ok,
            })

    return {
        "ok": all(row["ok"] for row in rows),
        "checks": rows,
        "passed": sum(1 for row in rows if row["ok"]),
        "total": len(rows),
        "mutations_performed": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoSellerAI live read-only E2E smoke")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    args = parser.parse_args()
    result = run_e2e(args.base_url)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
