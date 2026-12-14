"""CLI production readiness gate for AutoSellerAI."""
from __future__ import annotations

import argparse
import json

from app.os.release_readiness import get_production_readiness


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoSellerAI production readiness gate")
    parser.add_argument("--tenant-id", type=int, default=1)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Enforce production promotion blockers even when ENV is not production.",
    )
    parser.add_argument("--json", action="store_true", help="Print JSON report.")
    args = parser.parse_args()

    report = get_production_readiness(
        tenant_id=max(1, int(args.tenant_id)),
        strict=bool(args.strict),
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    else:
        summary = report["summary"]
        state = "READY" if report["ready_for_production"] else "BLOCKED"
        print(f"[production-readiness] {state}")
        print(
            f"passed={summary['passed']} warnings={summary['warnings']} "
            f"blockers={summary['blockers']} total={summary['total']}"
        )
        for row in report["checks"]:
            marker = {"pass": "OK", "warn": "WARN", "fail": "FAIL"}.get(row["status"], row["status"])
            blocking = " BLOCKER" if row["blocking"] and row["status"] == "fail" else ""
            print(f"[{marker}{blocking}] {row['label']}: {row['detail']}")
            if row["status"] != "pass" and row.get("remediation"):
                print(f"  -> {row['remediation']}")

    return 0 if report["ready_for_production"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
