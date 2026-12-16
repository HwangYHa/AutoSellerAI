"""Unified supplier sourcing + NAVER demand intelligence for Commerce OS v4.

This module intentionally keeps external market intelligence read-only. Supplier import
is handled by app.os.sourcing so all canonical product relationships are reconciled
after import.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from statistics import median
from typing import Any

from app.config import get_settings
from app.os.sourcing import import_supplier_product
from app.suppliers.registry import list_registered, search_all

SUPPLIER_LABELS = {
    "domeggook": "도매꾹",
    "domemai": "도매매",
    "onchannel": "온채널",
    "ownerclan": "오너클랜",
}


def _safe_int(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value or "").strip().replace(",", "")
    if text.startswith("<"):
        text = text[1:]
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return 0


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _json_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
    timeout: float = 10.0,
) -> Any:
    if params:
        query = urllib.parse.urlencode(params, doseq=True)
        url = f"{url}{'&' if '?' in url else '?'}{query}"
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=payload, method=method)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"외부 API HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"외부 API 연결 실패: {exc.reason}") from exc


def _trend_signal(keyword: str, months: int = 12) -> dict[str, Any]:
    settings = get_settings()
    client_id = str(settings.naver_api_hub_client_id or "").strip()
    client_secret = str(settings.naver_api_hub_client_secret or "").strip()
    if not client_id or not client_secret:
        return {
            "configured": False,
            "available": False,
            "source": "NAVER API HUB 검색어 트렌드",
            "error": "NAVER_API_HUB_CLIENT_ID/SECRET 미설정",
            "points": [],
        }

    today = date.today()
    start = today - timedelta(days=max(90, months * 31))
    payload = {
        "startDate": start.isoformat(),
        "endDate": today.isoformat(),
        "timeUnit": "month",
        "keywordGroups": [{"groupName": keyword, "keywords": [keyword]}],
    }
    try:
        result = _json_request(
            "https://naverapihub.apigw.ntruss.com/search-trend/v1/search",
            method="POST",
            headers={
                "X-NCP-APIGW-API-KEY-ID": client_id,
                "X-NCP-APIGW-API-KEY": client_secret,
            },
            body=payload,
        )
        points = list((result.get("results") or [{}])[0].get("data") or [])
        ratios = [_safe_float(row.get("ratio")) for row in points]
        recent = ratios[-3:] if ratios else []
        previous = ratios[-6:-3] if len(ratios) >= 6 else ratios[:-3]
        recent_avg = sum(recent) / len(recent) if recent else 0.0
        previous_avg = sum(previous) / len(previous) if previous else 0.0
        momentum = ((recent_avg - previous_avg) / previous_avg * 100.0) if previous_avg > 0 else 0.0
        avg_ratio = sum(ratios) / len(ratios) if ratios else 0.0
        peak_ratio = max(ratios) if ratios else 0.0
        trend_score = max(0.0, min(100.0, recent_avg * 0.75 + max(-30.0, min(30.0, momentum)) * 0.5 + 10.0))
        return {
            "configured": True,
            "available": True,
            "source": "NAVER API HUB 검색어 트렌드",
            "basis": "조회 기간 내 최고 검색시점을 100으로 한 상대값",
            "avg_ratio": round(avg_ratio, 2),
            "recent_ratio": round(recent_avg, 2),
            "peak_ratio": round(peak_ratio, 2),
            "momentum_pct": round(momentum, 2),
            "trend_score": round(trend_score, 1),
            "points": points,
            "error": "",
        }
    except Exception as exc:
        return {
            "configured": True,
            "available": False,
            "source": "NAVER API HUB 검색어 트렌드",
            "error": str(exc),
            "points": [],
        }


def _searchad_signature(timestamp: str, method: str, uri: str, secret_key: str) -> str:
    message = f"{timestamp}.{method}.{uri}".encode("utf-8")
    digest = hmac.new(secret_key.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _keyword_signal(keyword: str, hint_limit: int = 20) -> dict[str, Any]:
    settings = get_settings()
    api_key = str(settings.naver_ad_api_key or "").strip()
    secret_key = str(settings.naver_ad_secret_key or "").strip()
    customer_id = str(settings.naver_ad_customer_id or "").strip()
    if not api_key or not secret_key or not customer_id:
        return {
            "configured": False,
            "available": False,
            "source": "네이버 검색광고 키워드 도구",
            "error": "NAVER_AD_API_KEY/SECRET_KEY/CUSTOMER_ID 미설정",
            "related_keywords": [],
        }

    uri = "/keywordstool"
    method = "GET"
    timestamp = str(round(time.time() * 1000))
    headers = {
        "X-Timestamp": timestamp,
        "X-API-KEY": api_key,
        "X-Customer": customer_id,
        "X-Signature": _searchad_signature(timestamp, method, uri, secret_key),
    }
    try:
        payload = _json_request(
            f"https://api.searchad.naver.com{uri}",
            headers=headers,
            params={"hintKeywords": keyword, "showDetail": "1"},
        )
        rows = list(payload.get("keywordList") or [])
        exact = next(
            (row for row in rows if str(row.get("relKeyword") or "").replace(" ", "").casefold() == keyword.replace(" ", "").casefold()),
            rows[0] if rows else {},
        )
        pc = _safe_int(exact.get("monthlyPcQcCnt"))
        mobile = _safe_int(exact.get("monthlyMobileQcCnt"))
        total = pc + mobile
        comp = str(exact.get("compIdx") or "").strip()
        comp_penalty = {"높음": 25, "중간": 12, "낮음": 0, "HIGH": 25, "MEDIUM": 12, "LOW": 0}.get(comp, 10)
        demand_score = max(0.0, min(100.0, math.log10(max(total, 1)) / 5.0 * 100.0))
        related = []
        for row in rows[: max(1, hint_limit)]:
            rel_pc = _safe_int(row.get("monthlyPcQcCnt"))
            rel_mobile = _safe_int(row.get("monthlyMobileQcCnt"))
            related.append({
                "keyword": str(row.get("relKeyword") or ""),
                "monthly_pc": rel_pc,
                "monthly_mobile": rel_mobile,
                "monthly_total": rel_pc + rel_mobile,
                "competition": str(row.get("compIdx") or ""),
                "monthly_avg_pc_clicks": _safe_float(row.get("monthlyAvePcClkCnt")),
                "monthly_avg_mobile_clicks": _safe_float(row.get("monthlyAveMobileClkCnt")),
            })
        related.sort(key=lambda row: row["monthly_total"], reverse=True)
        return {
            "configured": True,
            "available": True,
            "source": "네이버 검색광고 키워드 도구",
            "basis": "전일부터 과거 30일 통합검색의 월간 PC/모바일 검색수 참고 지표",
            "monthly_pc": pc,
            "monthly_mobile": mobile,
            "monthly_total": total,
            "competition": comp,
            "competition_penalty": comp_penalty,
            "demand_score": round(demand_score, 1),
            "related_keywords": related,
            "error": "",
        }
    except Exception as exc:
        return {
            "configured": True,
            "available": False,
            "source": "네이버 검색광고 키워드 도구",
            "error": str(exc),
            "related_keywords": [],
        }


def _market_score(trend: dict[str, Any], keyword: dict[str, Any]) -> dict[str, Any]:
    demand = _safe_float(keyword.get("demand_score")) if keyword.get("available") else 0.0
    trend_score = _safe_float(trend.get("trend_score")) if trend.get("available") else 0.0
    competition_penalty = _safe_float(keyword.get("competition_penalty")) if keyword.get("available") else 10.0
    available_parts = int(bool(trend.get("available"))) + int(bool(keyword.get("available")))
    if available_parts == 2:
        score = demand * 0.55 + trend_score * 0.35 + max(0.0, 100.0 - competition_penalty * 3.0) * 0.10
    elif keyword.get("available"):
        score = demand * 0.85 + max(0.0, 100.0 - competition_penalty * 3.0) * 0.15
    elif trend.get("available"):
        score = trend_score
    else:
        score = 0.0
    return {
        "score": round(max(0.0, min(100.0, score)), 1),
        "demand_score": round(demand, 1),
        "trend_score": round(trend_score, 1),
        "competition_penalty": round(competition_penalty, 1),
        "signals_available": available_parts,
    }


def sourcing_intelligence(
    keyword: str,
    *,
    suppliers: list[str] | None = None,
    min_price: int = 3000,
    limit_per_supplier: int = 20,
    include_market_signals: bool = True,
) -> dict[str, Any]:
    keyword = str(keyword or "").strip()
    if not keyword:
        raise ValueError("검색어를 입력하세요.")

    registered = list_registered()
    requested = [str(x).strip() for x in (suppliers or []) if str(x).strip()]
    target_suppliers = requested or [row["supplier_id"] for row in registered if row.get("available")]
    supplier_items = search_all(
        keyword,
        limit_per_supplier=int(limit_per_supplier),
        min_price=int(min_price),
        suppliers=target_suppliers,
    )
    supplier_items.sort(
        key=lambda item: (
            float(item.supply_price or 0) <= 0,
            float(item.supply_price or 0),
            float(item.shipping_fee or 0),
        )
    )

    trend = _trend_signal(keyword) if include_market_signals else {"configured": False, "available": False, "points": []}
    keyword_stats = _keyword_signal(keyword) if include_market_signals else {"configured": False, "available": False, "related_keywords": []}
    market = _market_score(trend, keyword_stats)

    landed_costs = [
        float(item.supply_price or 0) + float(item.shipping_fee or 0)
        for item in supplier_items
        if float(item.supply_price or 0) > 0
    ]
    median_landed = median(landed_costs) if landed_costs else 0.0

    rows: list[dict[str, Any]] = []
    for item in supplier_items:
        landed = float(item.supply_price or 0) + float(item.shipping_fee or 0)
        cost_score = 50.0
        if median_landed > 0 and landed > 0:
            cost_score = max(0.0, min(100.0, (median_landed / landed) * 55.0))
        stock_score = 100.0 if int(item.stock or 0) > 0 else 55.0
        supplier_quality = (
            _safe_float(item.supplier_reliability) * 40.0
            + _safe_float(item.fulfillment_rate) * 35.0
            + max(0.0, 1.0 - _safe_float(item.stockout_rate)) * 25.0
        )
        item_score = market["score"] * 0.55 + cost_score * 0.20 + stock_score * 0.10 + supplier_quality * 0.15
        rows.append({
            "supplier_id": item.supplier_id,
            "supplier_name": SUPPLIER_LABELS.get(item.supplier_id, item.supplier_id),
            "supplier_product_id": item.raw_id,
            "source_url": item.raw_url,
            "name": item.name,
            "supply_price_krw": int(item.supply_price or 0),
            "shipping_fee_krw": int(item.shipping_fee or 0),
            "landed_cost_krw": int(landed),
            "retail_price_krw": int(item.retail_price or 0),
            "stock_qty": int(item.stock or 0),
            "moq": int(item.moq or 1),
            "lead_time_days": int(item.lead_time_days or 0),
            "category": item.category,
            "brand": item.brand,
            "origin": item.origin,
            "image_url": (item.images or [""])[0],
            "image_count": len(item.images or []),
            "supplier_reliability": round(_safe_float(item.supplier_reliability), 3),
            "fulfillment_rate": round(_safe_float(item.fulfillment_rate), 3),
            "stockout_rate": round(_safe_float(item.stockout_rate), 3),
            "sourcing_score": round(max(0.0, min(100.0, item_score)), 1),
        })
    rows.sort(key=lambda row: (-row["sourcing_score"], row["landed_cost_krw"] or 10**12))

    return {
        "ok": True,
        "keyword": keyword,
        "registered_suppliers": [
            {
                "supplier_id": row["supplier_id"],
                "display_name": SUPPLIER_LABELS.get(row["supplier_id"], row.get("display_name") or row["supplier_id"]),
                "available": bool(row.get("available")),
            }
            for row in registered
        ],
        "selected_suppliers": target_suppliers,
        "supplier_result_count": len(rows),
        "supplier_summary": {
            "connected": sum(1 for row in registered if row.get("available")),
            "searched": len(target_suppliers),
            "median_landed_cost_krw": int(median_landed),
        },
        "market": market,
        "naver_trend": trend,
        "naver_keyword": keyword_stats,
        "items": rows,
        "measurement": [
            {
                "tool": "네이버 데이터랩 / NAVER API HUB 검색어 트렌드",
                "metric": "검색어 트렌드·관심도 변화",
                "basis": "조회 기간 내 최고값을 100으로 한 상대값",
                "purpose": "시기별 관심도·상승/하락·계절성 파악",
            },
            {
                "tool": "네이버 검색광고 키워드 도구",
                "metric": "월간 PC/모바일 검색수·연관 키워드·경쟁도",
                "basis": "전일부터 과거 30일 통합검색 기반 참고 지표",
                "purpose": "실제 검색 규모와 연관 수요·경쟁 정도 비교",
            },
            {
                "tool": "공급처 통합검색",
                "metric": "공급가·배송비·재고·MOQ·출고기간",
                "basis": "연결된 공급처의 현재 조회값",
                "purpose": "판매 가능성·조달비·품절 위험 비교",
            },
        ],
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }


def import_sourcing_candidate(
    *,
    source: str,
    source_id: str,
    sell_price: float,
    ai_enhance: bool = True,
) -> dict[str, Any]:
    return import_supplier_product(source, source_id, sell_price, ai_enhance)
