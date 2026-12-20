"""Owner-only, fail-closed supplier schedule activation following real-data checks.

Usage inside seller-api container:
  python scripts/activate_supplier_refresh.py --confirm-live-readonly
  python scripts/activate_supplier_refresh.py --confirm-live-readonly --enable --interval-minutes 360

No external marketplace mutation, product link creation or PII output. The
--enable option writes ONE scheduler rule after the read-only checks pass.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from app.db import get_db
from app.os.models import OSAuditEvent
from app.os.supplier_live_audit import (
    SUPPORTED, supplier_live_data_audit, supplier_remote_sample,
)


def activation_blockers(audit: dict[str, Any], remote: dict[str, Any]) -> list[str]:
    """Pure validation logic for testing, no DB or network access."""
    blockers: list[str] = []
    if int(audit.get("cross_product_duplicate_count") or 0):
        blockers.append("CROSS_PRODUCT_SUPPLIER_IDENTITY_COLLISION")
    if not audit.get("read_only") or not remote.get("read_only"):
        blockers.append("READ_ONLY_PROBE_NOT_CONFIRMED")
    results = remote.get("results")
    if not isinstance(results, list) or not results:
        return blockers + ["SUPPLIER_API_RESULTS_MISSING"]
    grouped: dict[str, list[str]] = {}
    for result in results:
        code = str(result.get("supplier") or "")
        if code in SUPPORTED:
            grouped.setdefault(code, []).append(str(result.get("status") or "UNKNOWN"))
    for code in sorted(SUPPORTED):
        statuses = grouped.get(code, [])
        if not statuses:
            blockers.append(f"{code}:MISSING_PROBE")
        elif "UNCONFIGURED" in statuses:
            blockers.append(f"{code}:UNCONFIGURED")
        elif "NO_LINKED_SAMPLE" in statuses:
            # A configured supplier without linked items cannot prove detail-GET
            # works; fail closed instead of calling it production-ready.
            blockers.append(f"{code}:NO_LINKED_SAMPLE")
        elif any(status != "MATCH" for status in statuses):
            blockers.append(f"{code}:REMOTE_DIFFERENCE_OR_FAILURE")
    return blockers


def enable_refresh_schedule(interval_minutes: int) -> None:
    """Database-only admin action, after explicit owner action and checks."""
    from app.os.commerce_automation_models import OSSchedulerRule
    from app.os.scheduler import ensure_default_scheduler_rules

    ensure_default_scheduler_rules()
    with get_db() as db:
        row = db.query(OSSchedulerRule).filter_by(task_type="supplier_offer_sync").first()
        if row is None:
            raise RuntimeError("supplier_offer_sync scheduler rule not found")
        row.enabled = True
        row.interval_minutes = interval_minutes
        # A recent recorded live read-only verification is required for a future
        # schedule re-enable via the web UI. Write atomically with activation.
        db.add(OSAuditEvent(
            tenant_id=1, actor="owner-local-activation",
            action="supplier.refresh.activation_gate.passed",
            entity_type="scheduler_rule", entity_id=str(row.id),
            data_json=json.dumps({
                "verified_supplier_codes": sorted(SUPPORTED),
                "read_only_sample_per_supplier": 1,
                "interval_minutes": interval_minutes,
            }, ensure_ascii=False),
        ))
        # Preserve custom routing and payload from the current production DB.
        db.commit()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-live-readonly", action="store_true",
                        help="Explicitly call supplier read-only product detail APIs")
    parser.add_argument("--enable", action="store_true",
                        help="Enable the schedule only if all checks pass")
    parser.add_argument("--interval-minutes", type=int, default=360)
    args = parser.parse_args()
    if args.enable and not args.confirm_live_readonly:
        parser.error("--enable requires --confirm-live-readonly")
    if args.interval_minutes < 30 or args.interval_minutes > 1440:
        parser.error("Interval must be between 30 and 1440 minutes")

    audit = supplier_live_data_audit(tenant_id=1)
    if not args.confirm_live_readonly:
        print(json.dumps({
            "ok": True, "mode": "DB_AUDIT_ONLY",
            "activated": False,
            "linked": audit["linked_dropship_products"],
            "unlinked": audit["unlinked_dropship_products"],
            "duplicates": audit["cross_product_duplicate_count"],
            "next": "Rerun with --confirm-live-readonly to check external provider APIs",
        }, ensure_ascii=False))
        return 0 if not audit["cross_product_duplicate_count"] else 2

    remote = supplier_remote_sample(tenant_id=1, per_supplier=1)
    blockers = activation_blockers(audit, remote)
    report = {
        "ok": not blockers,
        "mode": "LIVE_READ_ONLY_GATE",
        "activated": False,
        "linked": audit["linked_dropship_products"],
        "unlinked": audit["unlinked_dropship_products"],
        "duplicates": audit["cross_product_duplicate_count"],
        "provider_status": [{
            "supplier": row.get("supplier"), "status": row.get("status")
        } for row in remote.get("results", [])],
        "blockers": blockers,
    }
    if blockers:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    if args.enable:
        enable_refresh_schedule(args.interval_minutes)
        report["activated"] = True
        report["interval_minutes"] = args.interval_minutes
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
