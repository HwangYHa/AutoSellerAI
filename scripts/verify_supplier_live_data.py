"""Read-only local validation of the connected supplier source-of-truth.

Run from repo root (or Docker): python scripts/verify_supplier_live_data.py
Optionally --remote-sample to compare one already-linked SKU per supplier
using the configured provider read-only detail adapter. Never writes orders,
listings, supplier links, credentials or audit history.
"""
from __future__ import annotations

import argparse
import json
from app.os.supplier_live_audit import supplier_live_data_audit, supplier_remote_sample

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenant-id", type=int, default=1)
    parser.add_argument("--sample-limit", type=int, default=15)
    parser.add_argument("--remote-sample", action="store_true")
    parser.add_argument("--per-supplier", type=int, default=1)
    args = parser.parse_args()
    report = supplier_live_data_audit(tenant_id=args.tenant_id, sample_limit=args.sample_limit)
    if args.remote_sample:
        report["remote"] = supplier_remote_sample(
            tenant_id=args.tenant_id, per_supplier=args.per_supplier)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["cross_product_duplicate_count"]:
        return 2
    # Opted-in remote probe must not return exit 0 when the providers failed.
    if args.remote_sample and not report["remote"]["ok"]:
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
