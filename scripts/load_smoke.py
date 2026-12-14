"""Concurrent read-only load smoke test for AutoSellerAI Commerce OS."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import os
import statistics
import time
from collections import Counter
from typing import Any

import httpx


DEFAULT_ENDPOINTS = (
    "/health",
    "/api/v4/overview",
    "/api/v4/products?limit=20",
    "/api/v4/orders?limit=20",
    "/api/v4/inventory?limit=20",
    "/api/v4/pricing?limit=20",
    "/api/v4/operations/runtime",
)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return float(ordered[rank])


def _headers() -> dict[str, str]:
    headers = {
        "X-AutoSeller-Tenant": str(os.getenv("AUTOSELLER_TENANT_ID", "1") or "1"),
    }
    token = str(os.getenv("SELLER_API_TOKEN", "") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    session = str(os.getenv("AUTOSELLER_SESSION_TOKEN", "") or "").strip()
    if session:
        headers["X-AutoSeller-Session"] = session
    return headers


def run_load_smoke(
    *,
    base_url: str,
    requests: int,
    concurrency: int,
    p95_limit_ms: float,
    max_error_rate: float,
) -> dict[str, Any]:
    total = max(1, int(requests))
    workers = max(1, min(int(concurrency), total))
    base = str(base_url).rstrip("/")
    headers = _headers()

    latencies: list[float] = []
    statuses: Counter[int] = Counter()
    errors: list[str] = []

    def one(index: int) -> tuple[int, float, str]:
        endpoint = DEFAULT_ENDPOINTS[index % len(DEFAULT_ENDPOINTS)]
        started = time.perf_counter()
        try:
            with httpx.Client(timeout=10.0, headers=headers) as client:
                response = client.get(base + endpoint)
            elapsed = (time.perf_counter() - started) * 1000.0
            detail = "" if response.status_code < 400 else response.text[:200]
            return response.status_code, elapsed, detail
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            return 0, elapsed, f"{type(exc).__name__}: {exc}"

    started_all = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(one, index) for index in range(total)]
        for future in concurrent.futures.as_completed(futures):
            status, elapsed, detail = future.result()
            statuses[status] += 1
            latencies.append(elapsed)
            if status < 200 or status >= 400:
                errors.append(f"status={status} {detail}"[:300])

    duration = max(time.perf_counter() - started_all, 0.0001)
    error_rate = len(errors) / total
    p95 = percentile(latencies, 95)
    p50 = percentile(latencies, 50)
    throughput = total / duration

    result = {
        "ok": error_rate <= max_error_rate and p95 <= p95_limit_ms,
        "requests": total,
        "concurrency": workers,
        "duration_seconds": round(duration, 3),
        "throughput_rps": round(throughput, 2),
        "latency_ms": {
            "min": round(min(latencies) if latencies else 0.0, 2),
            "mean": round(statistics.fmean(latencies) if latencies else 0.0, 2),
            "p50": round(p50, 2),
            "p95": round(p95, 2),
            "max": round(max(latencies) if latencies else 0.0, 2),
        },
        "status_counts": {str(key): value for key, value in sorted(statuses.items())},
        "errors": errors[:10],
        "thresholds": {
            "p95_limit_ms": float(p95_limit_ms),
            "max_error_rate": float(max_error_rate),
        },
        "error_rate": round(error_rate, 4),
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoSellerAI read-only load smoke")
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--p95-ms", type=float, default=5000.0)
    parser.add_argument("--max-error-rate", type=float, default=0.0)
    args = parser.parse_args()

    result = run_load_smoke(
        base_url=args.base_url,
        requests=args.requests,
        concurrency=args.concurrency,
        p95_limit_ms=args.p95_ms,
        max_error_rate=args.max_error_rate,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
