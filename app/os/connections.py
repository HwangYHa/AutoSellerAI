"""Unified connection registry for Seller OS settings.

Authentication/read capability and verified automatic ordering are intentionally
separate. A supplier is not considered safe for auto-order merely because login
credentials exist.
"""
from __future__ import annotations

from typing import Any

from app.config import get_settings
from app.os.drivers import supplier_driver_status


def _commerce_secret_valid(value: str) -> bool:
    secret = (value or "").strip().strip('"').strip("'")
    if secret.startswith("$$"):
        secret = secret.replace("$$", "$")
    return len(secret) == 29 and secret.startswith(("$2a$", "$2b$", "$2y$"))


def _supplier_row(code: str, name: str, configured: bool, capabilities: list[str]) -> dict[str, Any]:
    driver = supplier_driver_status(code)
    return {
        "code": code,
        "name": name,
        "kind": "공급처",
        "configured": configured,
        "capabilities": capabilities,
        "auto_order_verified": bool(driver.get("can_create_order")),
        "driver_note": driver.get("note", ""),
    }


def get_connections() -> list[dict[str, Any]]:
    s = get_settings()
    return [
        {
            "code": "coupang",
            "name": "쿠팡",
            "kind": "판매채널",
            "configured": bool(s.coupang_access_key and s.coupang_secret_key and s.coupang_vendor_id),
            "capabilities": ["catalog_read", "order_read", "listing_write", "tracking_write"],
            "auto_order_verified": None,
            "driver_note": "",
        },
        {
            "code": "smartstore",
            "name": "네이버 스마트스토어",
            "kind": "판매채널",
            "configured": bool(s.naver_client_id and _commerce_secret_valid(s.naver_client_secret)),
            "capabilities": ["catalog_read", "order_read", "listing_write", "tracking_write"],
            "auto_order_verified": None,
            "driver_note": "",
        },
        _supplier_row(
            "ownerclan",
            "오너클랜",
            bool(s.ownerclan_username and s.ownerclan_password),
            ["search", "detail_read", "order_read", "legacy_order_api"],
        ),
        _supplier_row(
            "domeggook",
            "도매꾹",
            bool(s.domeggook_api_key),
            ["search", "detail_read"],
        ),
        _supplier_row(
            "domemai",
            "도매매",
            bool(s.domemai_api_key or s.domeggook_api_key),
            ["search", "detail_read"],
        ),
        _supplier_row(
            "onchannel",
            "온채널",
            bool(s.onchannel_openapi_token or (s.onchannel_login_id and s.onchannel_login_pw)),
            ["search", "detail_read", "approval"] + (["order_read"] if s.onchannel_openapi_token else []),
        ),
        _supplier_row(
            "domesin",
            "도매의신",
            bool(s.domesin_member_id and s.domesin_api_key),
            ["search", "detail_read", "order_read"],
        ),
        {
            "code": "claude",
            "name": "Claude",
            "kind": "AI",
            "configured": bool(s.claude_api_key),
            "capabilities": ["text_generation", "scoring"],
            "auto_order_verified": None,
            "driver_note": "",
        },
        {
            "code": "openai",
            "name": "OpenAI",
            "kind": "AI",
            "configured": bool(s.openai_api_key),
            "capabilities": ["image_generation"],
            "auto_order_verified": None,
            "driver_note": "",
        },
        {
            "code": "redis",
            "name": "Redis / RQ",
            "kind": "인프라",
            "configured": bool(s.redis_url),
            "capabilities": ["background_jobs"],
            "auto_order_verified": None,
            "driver_note": "",
        },
    ]


def get_connection_summary() -> dict[str, Any]:
    rows = get_connections()
    sales = [x for x in rows if x["kind"] == "판매채널"]
    suppliers = [x for x in rows if x["kind"] == "공급처"]
    return {
        "rows": rows,
        "sales_ready": any(x["configured"] for x in sales),
        "supplier_ready": any(x["configured"] for x in suppliers),
        "verified_auto_order_suppliers": sum(1 for x in suppliers if x["auto_order_verified"]),
        "configured": sum(1 for x in rows if x["configured"]),
        "total": len(rows),
    }


def probe_supplier_api(code: str) -> dict[str, Any]:
    from app.suppliers.adapter_domesin import DomesinAdapter
    from app.suppliers.domeggook_openapi import test_connection
    from app.suppliers.onchannel_openapi import onchannel_openapi
    from app.suppliers.ownerclan import get_ownerclan_client

    connection = next((row for row in get_connections() if row["kind"] == "공급처" and row["code"] == code), None)
    if connection is None:
        raise LookupError("공급처를 찾을 수 없습니다.")
    if not connection["configured"] or (code == "onchannel" and not onchannel_openapi.is_available()):
        return {"ok": False, "message": "공식 API 인증 설정이 필요합니다."}
    try:
        if code == "domesin":
            DomesinAdapter().get_balance()
        elif code == "onchannel":
            onchannel_openapi.get_balance()
        elif code == "ownerclan":
            get_ownerclan_client().list_items(search="생활", first=1)
        elif not test_connection("supply" if code == "domemai" else "dome")["ok"]:
            raise RuntimeError
    except Exception:
        return {"ok": False, "message": "API 조회에 실패했습니다. 계정의 인증 정보와 접근 권한을 확인하세요."}
    return {"ok": True, "message": "공급처 공식 API 조회에 성공했습니다."}


def connection_settings_view() -> dict[str, Any]:
    from app.config import get_base_settings
    from app.security.data_protection import encryption_enabled
    from app.security.integration_settings import FIELDS, connection_overrides

    configured = connection_overrides()
    base = get_base_settings()
    return {"can_save": encryption_enabled(), "profiles": [
        {"code": code, "name": name, "fields": [
            {"key": field, "label": label, "saved": field in configured,
             "configured": bool(configured.get(field, getattr(base, field)))}
            for field, label in fields.items()
        ]}
        for code, (name, fields) in FIELDS.items()
    ]}


def update_connection_settings(code: str, values: dict[str, str], remove: set[str]) -> None:
    from pydantic import TypeAdapter, ValidationError

    from app.config import Settings
    from app.platforms.smartstore import commerce_secret_valid, normalize_commerce_secret
    from app.security.integration_settings import FIELDS, save_connection

    fields = FIELDS[code][1]
    if (values.keys() | remove) - fields.keys() or values.keys() & remove:
        raise ValueError("지원하지 않는 설정 항목입니다.")

    validated = {}
    for field, raw in values.items():
        value = raw.strip()
        if not value:
            continue
        try:
            if len(value) > 4096:
                raise ValueError
            parsed = TypeAdapter(Settings.model_fields[field].annotation).validate_python(value)
            if field == "naver_client_secret":
                parsed = normalize_commerce_secret(value)
                if not commerce_secret_valid(parsed):
                    raise ValueError
            if field == "ownerclan_environment" and value not in {"production", "sandbox"}:
                raise ValueError
        except (ValidationError, ValueError):
            raise ValueError(f"{fields[field]} 입력 형식을 확인하세요.") from None
        validated[field] = parsed
    if not validated and not remove:
        raise ValueError("저장할 설정값을 입력하세요.")
    save_connection(code, validated, remove)


def configured_order_channels() -> list[str]:
    from app.security.integration_settings import MARKETPLACE_REQUIREMENTS

    settings = get_settings()
    return [
        code for code, keys in MARKETPLACE_REQUIREMENTS.items()
        if all(str(getattr(settings, key)).strip() for key in keys)
    ]


def probe_marketplace_orders(code: str) -> dict[str, Any]:
    from app.platforms.coupang import get_coupang_uploader
    from app.platforms.smartstore import get_smartstore_uploader

    if code not in configured_order_channels():
        return {"ok": False, "message": "판매채널 API 인증 정보를 먼저 저장하세요."}
    try:
        if code == "coupang":
            get_coupang_uploader().get_orders(hours_back=1, limit=1, raise_on_error=True)
        else:
            get_smartstore_uploader().get_orders(limit=1, raise_on_error=True)
    except Exception:
        return {"ok": False, "message": "주문 목록 조회에 실패했습니다. API 인증 정보와 주문 조회 권한을 확인하세요."}
    return {"ok": True, "message": "판매채널 주문 목록을 조회했습니다."}
