"""Read-only integration validation for MercantOS.

Validation never performs marketplace/supplier mutations. Results are cached in-process so
the integration board can distinguish:
- configured: credentials exist
- verified: a documented read-only API call succeeded
"""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Any

from app.integrations.marketplaces.registry import get_marketplace_adapter, list_marketplace_adapters
from app.suppliers.registry import get_adapter, list_registered

_lock = Lock()
_cache: dict[str, dict[str, Any]] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _store(kind: str, code: str, result: dict[str, Any]) -> dict[str, Any]:
    row = {
        "kind": kind,
        "code": code,
        "ok": bool(result.get("ok")),
        "status": "verified" if result.get("ok") else "failed",
        "checked_at": _now(),
        "detail": str(result.get("message") or result.get("error") or "")[:500],
        "api": str(result.get("api") or ""),
        "legacy": bool(result.get("legacy")),
        "configured_only": bool(result.get("configured_only")),
    }
    with _lock:
        _cache[f"{kind}:{code}"] = row
    return row


def validation_snapshot(kind: str, code: str) -> dict[str, Any] | None:
    with _lock:
        value = _cache.get(f"{kind}:{str(code).strip().lower()}")
        return dict(value) if value else None


def validate_marketplace(code: str) -> dict[str, Any]:
    platform = str(code or "").strip().lower()
    try:
        adapter = get_marketplace_adapter(platform)
        rows = adapter.validate_readonly_credentials(limit=1)
        return _store(
            "marketplace",
            platform,
            {"ok": True, "message": f"읽기 전용 주문 API 검증 성공 · {len(rows)}건 반환", "api": "collect_orders"},
        )
    except Exception as exc:
        return _store("marketplace", platform, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})


def validate_supplier(code: str) -> dict[str, Any]:
    supplier = str(code or "").strip().lower()
    adapter = get_adapter(supplier)
    if not adapter:
        return _store("supplier", supplier, {"ok": False, "error": "등록되지 않은 공급처"})
    if not adapter.is_available():
        return _store("supplier", supplier, {"ok": False, "error": "자격증명 미설정"})
    try:
        checker = getattr(adapter, "test_connection", None)
        if not callable(checker):
            return _store(
                "supplier",
                supplier,
                {"ok": False, "error": "읽기 전용 연결검증을 지원하지 않는 Adapter"},
            )
        result = checker()
        if not isinstance(result, dict):
            result = {"ok": bool(result), "message": "연결 검증 완료"}
        return _store("supplier", supplier, result)
    except Exception as exc:
        return _store("supplier", supplier, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})


def validate_integrations(
    *,
    marketplaces: list[str] | None = None,
    suppliers: list[str] | None = None,
) -> dict[str, Any]:
    market_codes = [str(x).lower() for x in (marketplaces or list_marketplace_adapters())]
    supplier_codes = [str(x["supplier_id"]).lower() for x in list_registered()] if suppliers is None else [
        str(x).lower() for x in suppliers
    ]
    market_results = [validate_marketplace(code) for code in market_codes]
    supplier_results = [validate_supplier(code) for code in supplier_codes]
    rows = market_results + supplier_results
    return {
        "ok": bool(rows) and all(bool(row.get("ok")) for row in rows),
        "marketplaces": market_results,
        "suppliers": supplier_results,
        "passed": sum(1 for row in rows if row.get("ok")),
        "failed": sum(1 for row in rows if not row.get("ok")),
        "total": len(rows),
        "mutations_performed": 0,
    }
