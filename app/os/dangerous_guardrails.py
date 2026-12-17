"""Hard guardrails for money/external-state mutations.

This module is deliberately deterministic and DB-backed. It is evaluated at the
last common execution boundary (execute_idempotent) so API, automation and worker
callers cannot bypass it.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any

from app.db import get_db
from app.os.models import OSListing, OSOperationExecution


DANGEROUS_ACTIONS = {
    "marketplace.publish",
    "marketplace.price.update",
    "marketplace.stock.update",
    "marketplace.tracking.register",
    "supplier.order",
    "supplier.offer.switch",
}


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except Exception:
        return default


def policy() -> dict[str, int]:
    return {
        "max_price_change_bps": _env_int("DANGEROUS_MAX_PRICE_CHANGE_BPS", 2000),
        "max_mutations_per_hour": _env_int("DANGEROUS_MAX_MUTATIONS_PER_HOUR", 60),
        "max_supplier_orders_per_hour": _env_int("DANGEROUS_MAX_SUPPLIER_ORDERS_PER_HOUR", 20),
        "failure_streak_threshold": _env_int("DANGEROUS_FAILURE_STREAK_THRESHOLD", 5),
        "failure_cooldown_minutes": _env_int("DANGEROUS_FAILURE_COOLDOWN_MINUTES", 30),
    }


def _recent_failure_streak(db, *, tenant_id: int, action_type: str, threshold: int) -> tuple[int, datetime | None]:
    rows = (
        db.query(OSOperationExecution)
        .filter(
            OSOperationExecution.tenant_id == int(tenant_id),
            OSOperationExecution.action_type == str(action_type),
        )
        .order_by(OSOperationExecution.id.desc())
        .limit(max(1, threshold))
        .all()
    )
    streak = 0
    last_failure_at = None
    for row in rows:
        if str(row.status or "") != "failed":
            break
        streak += 1
        last_failure_at = last_failure_at or row.finished_at or row.started_at or row.created_at
    return streak, last_failure_at


def evaluate_dangerous_operation(
    *,
    tenant_id: int,
    action_type: str,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return deterministic allow/block decision for a dangerous action."""
    action = str(action_type or "")
    if action not in DANGEROUS_ACTIONS:
        return {"allowed": True, "action_type": action, "reasons": [], "policy": policy()}

    now = now or datetime.utcnow()
    cfg = policy()
    reasons: list[str] = []
    evidence: dict[str, Any] = {}

    with get_db() as db:
        hour_ago = now - timedelta(hours=1)
        recent_mutations = (
            db.query(OSOperationExecution)
            .filter(
                OSOperationExecution.tenant_id == int(tenant_id),
                OSOperationExecution.action_type.in_(sorted(DANGEROUS_ACTIONS)),
                OSOperationExecution.created_at >= hour_ago,
                OSOperationExecution.status.in_(["running", "succeeded"]),
            )
            .count()
        )
        evidence["mutations_last_hour"] = int(recent_mutations)
        if recent_mutations >= cfg["max_mutations_per_hour"]:
            reasons.append("hourly_mutation_limit")

        if action == "supplier.order":
            recent_orders = (
                db.query(OSOperationExecution)
                .filter(
                    OSOperationExecution.tenant_id == int(tenant_id),
                    OSOperationExecution.action_type == "supplier.order",
                    OSOperationExecution.created_at >= hour_ago,
                    OSOperationExecution.status.in_(["running", "succeeded"]),
                )
                .count()
            )
            evidence["supplier_orders_last_hour"] = int(recent_orders)
            if recent_orders >= cfg["max_supplier_orders_per_hour"]:
                reasons.append("hourly_supplier_order_limit")

        streak, last_failure_at = _recent_failure_streak(
            db,
            tenant_id=int(tenant_id),
            action_type=action,
            threshold=cfg["failure_streak_threshold"],
        )
        evidence["failure_streak"] = streak
        evidence["last_failure_at"] = last_failure_at.isoformat() if last_failure_at else None
        if streak >= cfg["failure_streak_threshold"] and last_failure_at:
            open_until = last_failure_at + timedelta(minutes=cfg["failure_cooldown_minutes"])
            evidence["circuit_open_until"] = open_until.isoformat()
            if now < open_until:
                reasons.append("failure_circuit_open")

        if action == "marketplace.price.update":
            platform = str(payload.get("platform") or "").lower()
            external_product_id = str(payload.get("external_product_id") or "")
            account_key = str(payload.get("account_key") or "")
            query = db.query(OSListing).filter(
                OSListing.tenant_id == int(tenant_id),
                OSListing.platform == platform,
                OSListing.external_product_id == external_product_id,
            )
            if account_key:
                query = query.filter(OSListing.account_key == account_key)
            listing = query.order_by(OSListing.id.desc()).first()
            new_price = int(payload.get("price_krw") or 0)
            if listing and int(listing.sale_price_krw or 0) > 0 and new_price > 0:
                current = int(listing.sale_price_krw)
                delta_bps = abs(new_price - current) * 10_000 // current
                evidence.update({
                    "listing_id": int(listing.id),
                    "current_price_krw": current,
                    "requested_price_krw": new_price,
                    "price_change_bps": delta_bps,
                })
                if delta_bps > cfg["max_price_change_bps"]:
                    reasons.append("price_change_limit")

    return {
        "allowed": not reasons,
        "action_type": action,
        "reasons": reasons,
        "policy": cfg,
        "evidence": evidence,
    }


def guardrail_status(*, tenant_id: int) -> dict[str, Any]:
    """Expose current derived circuit/throughput state without mutating anything."""
    now = datetime.utcnow()
    checks = []
    for action in sorted(DANGEROUS_ACTIONS):
        checks.append(evaluate_dangerous_operation(
            tenant_id=int(tenant_id),
            action_type=action,
            payload={},
            now=now,
        ))
    return {"ok": True, "tenant_id": int(tenant_id), "policy": policy(), "actions": checks}
