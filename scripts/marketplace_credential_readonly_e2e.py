"""Credentialed marketplace E2E that is intentionally LIVE and READ-ONLY.

Coupang does not provide a seller API sandbox, and Naver Commerce documents the
production host for development. Therefore this verifier never performs
publish/price/stock/tracking mutations. It only performs a minimal order-read
request after explicit operator confirmation.

No order values, buyer names, receiver addresses, phone numbers or other PII are
printed. Only counts and response field names are reported.
"""
from __future__ import annotations

import argparse
import json
from typing import Any

from app.integrations.marketplaces import get_marketplace_adapter


SUPPORTED = ("coupang", "smartstore")


def _sanitize_shape(rows: list[dict[str, Any]]) -> dict[str, Any]:
    first = rows[0] if rows else {}
    return {
        "count": len(rows),
        "first_row_keys": sorted(str(key) for key in first.keys())[:80],
    }


def verify_platform(platform: str, *, limit: int = 1) -> dict[str, Any]:
    code = str(platform or "").strip().lower()
    if code not in SUPPORTED:
        raise ValueError(f"지원하지 않는 판매채널: {platform}")

    adapter = get_marketplace_adapter(code, account_key="credential-e2e")
    probe = getattr(adapter, "validate_readonly_credentials", None)
    if callable(probe):
        rows = probe(limit=max(1, min(int(limit), 1)))
    else:
        rows = adapter.collect_orders(hours_back=24, limit=max(1, min(int(limit), 1)))
    normalized = [dict(row) for row in rows if isinstance(row, dict)]

    return {
        "platform": code,
        "ok": True,
        "mode": "live-readonly",
        "operation": "collect_orders",
        "mutations_performed": 0,
        "privacy": {
            "order_values_emitted": False,
            "pii_emitted": False,
        },
        **_sanitize_shape(normalized),
    }


def run(platforms: list[str]) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for platform in platforms:
        try:
            results.append(verify_platform(platform))
        except Exception as exc:
            results.append({
                "platform": platform,
                "ok": False,
                "mode": "live-readonly",
                "operation": "collect_orders",
                "mutations_performed": 0,
                "privacy": {
                    "order_values_emitted": False,
                    "pii_emitted": False,
                },
                "error": f"{type(exc).__name__}: {exc}"[:500],
            })

    return {
        "ok": all(row["ok"] for row in results),
        "mode": "live-readonly",
        "results": results,
        "mutations_performed": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Credentialed LIVE read-only marketplace E2E verifier"
    )
    parser.add_argument(
        "--platform",
        choices=("all", *SUPPORTED),
        default="all",
    )
    parser.add_argument(
        "--confirm-live-readonly",
        action="store_true",
        help=(
            "Required safety acknowledgement. This accesses the real seller account "
            "with read-only order collection and performs zero mutations."
        ),
    )
    args = parser.parse_args()

    if not args.confirm_live_readonly:
        print(
            json.dumps(
                {
                    "ok": False,
                    "refused": True,
                    "reason": (
                        "실제 판매자 계정의 읽기 전용 API에 접근하므로 "
                        "--confirm-live-readonly 확인이 필요합니다."
                    ),
                    "mutations_performed": 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    platforms = list(SUPPORTED) if args.platform == "all" else [args.platform]
    result = run(platforms)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
