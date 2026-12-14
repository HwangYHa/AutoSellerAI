"""Central SaaS plan policy and quota enforcement for Commerce OS v4."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.os.automation_models import OSAutomationRule
from app.os.saas_models import (
    OSMarketplaceAccount,
    OSSupplierAccount,
    OSTenant,
    OSTenantUsageDaily,
    OSUser,
)
from app.os.schema import ensure_os_schema


class PlanLimitError(PermissionError):
    def __init__(
        self,
        message: str,
        *,
        code: str,
        plan_code: str,
        limit: int | None = None,
        used: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.plan_code = plan_code
        self.limit = limit
        self.used = used


@dataclass(frozen=True)
class PlanPolicy:
    code: str
    label: str
    features: frozenset[str]
    limits: dict[str, int | None]


PLAN_POLICIES: dict[str, PlanPolicy] = {
    "free": PlanPolicy(
        code="free",
        label="Free",
        features=frozenset({
            "commerce.read",
            "inventory",
            "pricing",
            "settlement",
            "workflow",
            "ai_agent",
        }),
        limits={
            "users": 1,
            "marketplace_accounts": 1,
            "supplier_accounts": 1,
            "workflow_rules": 3,
            "ai_agent_daily": 20,
        },
    ),
    "starter": PlanPolicy(
        code="starter",
        label="Starter",
        features=frozenset({
            "commerce.read",
            "inventory",
            "pricing",
            "settlement",
            "workflow",
            "ai_agent",
            "bulk_operations",
        }),
        limits={
            "users": 3,
            "marketplace_accounts": 2,
            "supplier_accounts": 2,
            "workflow_rules": 20,
            "ai_agent_daily": 200,
        },
    ),
    "pro": PlanPolicy(
        code="pro",
        label="Pro",
        features=frozenset({
            "commerce.read",
            "inventory",
            "pricing",
            "settlement",
            "workflow",
            "ai_agent",
            "bulk_operations",
            "advanced_automation",
        }),
        limits={
            "users": 10,
            "marketplace_accounts": 5,
            "supplier_accounts": 10,
            "workflow_rules": 100,
            "ai_agent_daily": 2000,
        },
    ),
    "owner": PlanPolicy(
        code="owner",
        label="Owner",
        features=frozenset({
            "commerce.read",
            "inventory",
            "pricing",
            "settlement",
            "workflow",
            "ai_agent",
            "bulk_operations",
            "advanced_automation",
            "unlimited",
        }),
        limits={
            "users": None,
            "marketplace_accounts": None,
            "supplier_accounts": None,
            "workflow_rules": None,
            "ai_agent_daily": None,
        },
    ),
}


def normalize_plan_code(value: str) -> str:
    code = str(value or "free").strip().lower()
    return code if code in PLAN_POLICIES else "free"


def tenant_plan(tenant_id: int) -> PlanPolicy:
    ensure_os_schema()
    with get_db() as db:
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant is None:
            raise LookupError("Tenant를 찾을 수 없습니다.")
        return PLAN_POLICIES[normalize_plan_code(tenant.plan_code)]


def require_feature(tenant_id: int, feature: str) -> PlanPolicy:
    policy = tenant_plan(tenant_id)
    if "unlimited" in policy.features or str(feature) in policy.features:
        return policy
    raise PlanLimitError(
        f"{policy.label} 플랜에서는 '{feature}' 기능을 사용할 수 없습니다.",
        code="FEATURE_NOT_INCLUDED",
        plan_code=policy.code,
    )


def _resource_count(tenant_id: int, resource: str) -> int:
    with get_db() as db:
        if resource == "users":
            return int(
                db.query(OSUser)
                .filter(OSUser.tenant_id == int(tenant_id), OSUser.status == "active")
                .count()
            )
        if resource == "marketplace_accounts":
            return int(
                db.query(OSMarketplaceAccount)
                .filter(
                    OSMarketplaceAccount.tenant_id == int(tenant_id),
                    OSMarketplaceAccount.status == "active",
                )
                .count()
            )
        if resource == "supplier_accounts":
            return int(
                db.query(OSSupplierAccount)
                .filter(
                    OSSupplierAccount.tenant_id == int(tenant_id),
                    OSSupplierAccount.status == "active",
                )
                .count()
            )
        if resource == "workflow_rules":
            return int(
                db.query(OSAutomationRule)
                .filter(OSAutomationRule.tenant_id == int(tenant_id))
                .count()
            )
    raise ValueError(f"지원하지 않는 plan resource: {resource}")


def require_resource_capacity(
    tenant_id: int,
    resource: str,
    *,
    additional: int = 1,
) -> dict[str, Any]:
    policy = tenant_plan(tenant_id)
    limit = policy.limits.get(resource)
    used = _resource_count(tenant_id, resource)
    requested = max(0, int(additional))

    if limit is not None and used + requested > int(limit):
        raise PlanLimitError(
            f"{policy.label} 플랜의 {resource} 한도({limit})를 초과합니다.",
            code="RESOURCE_QUOTA_EXCEEDED",
            plan_code=policy.code,
            limit=int(limit),
            used=used,
        )
    return {
        "plan_code": policy.code,
        "resource": resource,
        "used": used,
        "limit": limit,
        "remaining": None if limit is None else max(0, int(limit) - used),
    }


def daily_usage(tenant_id: int, metric: str, *, usage_date: date | None = None) -> int:
    ensure_os_schema()
    day = usage_date or date.today()
    with get_db() as db:
        row = db.query(OSTenantUsageDaily).filter(
            OSTenantUsageDaily.tenant_id == int(tenant_id),
            OSTenantUsageDaily.usage_date == day,
            OSTenantUsageDaily.metric == str(metric),
        ).first()
        return int(row.used or 0) if row else 0


def consume_daily_usage(
    tenant_id: int,
    metric: str,
    *,
    amount: int = 1,
    usage_date: date | None = None,
) -> dict[str, Any]:
    """Atomically consume one daily metered quota.

    The unique tenant/date/metric row protects double-row creation. PostgreSQL
    row locking serializes concurrent increments after creation.
    """
    ensure_os_schema()
    policy = tenant_plan(tenant_id)
    limit = policy.limits.get(metric)
    increment = max(0, int(amount))
    day = usage_date or date.today()

    for attempt in range(2):
        try:
            with get_db() as db:
                query = db.query(OSTenantUsageDaily).filter(
                    OSTenantUsageDaily.tenant_id == int(tenant_id),
                    OSTenantUsageDaily.usage_date == day,
                    OSTenantUsageDaily.metric == str(metric),
                )
                if db.get_bind().dialect.name == "postgresql":
                    query = query.with_for_update()
                row = query.first()
                if row is None:
                    row = OSTenantUsageDaily(
                        tenant_id=int(tenant_id),
                        usage_date=day,
                        metric=str(metric),
                        used=0,
                        updated_at=datetime.utcnow(),
                    )
                    db.add(row)
                    db.flush()

                used = int(row.used or 0)
                if limit is not None and used + increment > int(limit):
                    raise PlanLimitError(
                        f"{policy.label} 플랜의 일일 {metric} 한도({limit})를 초과했습니다.",
                        code="DAILY_QUOTA_EXCEEDED",
                        plan_code=policy.code,
                        limit=int(limit),
                        used=used,
                    )

                row.used = used + increment
                row.updated_at = datetime.utcnow()
                db.commit()
                return {
                    "plan_code": policy.code,
                    "metric": metric,
                    "used": int(row.used),
                    "limit": limit,
                    "remaining": None if limit is None else max(0, int(limit) - int(row.used)),
                    "usage_date": day.isoformat(),
                }
        except IntegrityError:
            if attempt == 0:
                continue
            raise
    raise RuntimeError("usage metering retry exhausted")


def plan_snapshot(tenant_id: int) -> dict[str, Any]:
    policy = tenant_plan(tenant_id)
    resources: dict[str, Any] = {}
    for resource in ("users", "marketplace_accounts", "supplier_accounts", "workflow_rules"):
        used = _resource_count(tenant_id, resource)
        limit = policy.limits.get(resource)
        resources[resource] = {
            "used": used,
            "limit": limit,
            "remaining": None if limit is None else max(0, int(limit) - used),
        }

    ai_used = daily_usage(tenant_id, "ai_agent_daily")
    ai_limit = policy.limits.get("ai_agent_daily")
    return {
        "plan_code": policy.code,
        "label": policy.label,
        "features": sorted(policy.features),
        "resources": resources,
        "daily_usage": {
            "ai_agent_daily": {
                "used": ai_used,
                "limit": ai_limit,
                "remaining": None if ai_limit is None else max(0, int(ai_limit) - ai_used),
            }
        },
    }
