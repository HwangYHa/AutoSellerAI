"""Unified sourcing intelligence for the Next.js Commerce Console.

This module keeps supplier search, NAVER demand signals and import handoff behind
Commerce OS v4 so the web console never talks directly to supplier/NAVER APIs.
External reads are fail-soft: missing credentials or a provider error returns an
availability/error field while supplier sourcing remains usable.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import time
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app.os.sourcing import import_supplier_product
from app.suppliers.registry import list_registered, search_all


SUPPLIER_LABELS = {
    "domeggook": "도매꾹",
    "domemai": "도매매",
    "onchannel": "온채널",
    "ownerclan": "오너클랜",
}


def _env(*names: str) -> str:
    for name in names:
        value = str(os.getenv(name, "") or "").strip()
        if value:
            return value
    return ""


def _json_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 12,
) -> Any:
    payload = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = Request(url, data=payload, method=method.upper())
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _parse_count(value: Any) -> int:
    if isinstance(value, (int, float)):
        return max(0, int(value))
    text = str(value or "").strip().replace(",", "")
    if text.startswith("<"):
        digits = "".join(ch for ch in text if ch.isdigit())
        return int(digits or 10)
    try:
        return max(0, int(float(text)))
    except (TypeError, ValueError):
        return 0


def provider_status() -> dict[str, Any]:
    datalab_id = _env("NAVER_API_HUB_CLIENT_ID", "NAVER_APIHUB_CLIENT_ID")
    datalab_secret = _env("NAVER_API_HUB_CLIENT_SECRET", "NAVER_APIHUB_CLIENT_SECRET")
    searchads_key = _env("NAVER_SEARCHADS_API_KEY", "NAVER_SEARCH_ADS_API_KEY")
    searchads_secret = _env("NAVER_SEARCHADS_SECRET_KEY", "NAVER_SEARCH_ADS_SECRET_KEY")
    searchads_customer = _env("NAVER_SEARCHADS_CUSTOMER_ID", "NAVER_SEARCH_ADS_CUSTOMER_ID")
    suppliers = list_registered()
    return {
        "naver_datalab": {
            "configured": bool(datalab_id and datalab_secret),
            "provider": "NAVER API HUB",
            "metric": "검색 관심도 상대값(기간 내 최고 100)",
        },
        "naver_searchads": {
            "configured": bool(searchads_key and searchads_secret and searchads_customer),
            "provider": "NAVER Search Ads API",
            "metric": "월간 PC/모바일 검색수·연관 키워드",
        },
        "suppliers": suppliers,
        "suppliers_configured": sum(1 for row in suppliers if row.get("available")),
    }


def _datalab(keyword: str, days: int = 365) -> dict[str, Any]:
    client_id = _env("NAVER_API_HUB_CLIENT_ID", "NAVER_APIHUB_CLIENT_ID")
    client_secret = _env("NAVER_API_HUB_CLIENT_SECRET", "NAVER_APIHUB_CLIENT_SECRET")
    if not client_id or not client_secret:
        return {
            "available": False,
            "configured": False,
            "source": "NAVER API HUB 검색어 트렌드",
            "reason": "NAVER_API_HUB_CLIENT_ID/CLIENT_SECRET 미설정",
            "series": [],
        }

    end = date.today()
    start = end - timedelta(days=max(30, min(int(days), 1825)))
    url = _env("NAVER_API_HUB_SEARCH_TREND_URL") or (
        "https://naverapihub.apigw.ntruss.com/search-trend/v1/search"
    )
    body = {
        "startDate": start.isoformat(),
        "endDate": end.isoformat(),
        "timeUnit": "week",
        "keywordGroups": [{"groupName": keyword[:30], "keywords": [keyword[:50]]}],
    }
    headers = {
        "X-NCP-APIGW-API-KEY-ID": client_id,
        "X-NCP-APIGW-API-KEY": client_secret,
    }
    try:
        payload = _json_request("POST", url, headers=headers, body=body)
        rows = (((payload or {}).get("results") or [{}])[0].get("data") or [])
        series = [
            {"period": str(row.get("period") or ""), "ratio": float(row.get("ratio") or 0)}
            for row in rows
        ]
        ratios = [row["ratio"] for row in series]
        recent = ratios[-4:] if ratios else []
        previous = ratios[-8:-4] if len(ratios) >= 8 else ratios[:-4]
        recent_avg = sum(recent) / len(recent) if recent else 0.0
        prev_avg = sum(previous) / len(previous) if previous else recent_avg
        momentum = recent_avg - prev_avg
        peak_ratio = max(ratios, default=0.0)
        peak_index = ratios.index(peak_ratio) if ratios and peak_ratio in ratios else -1
        peak_period = series[peak_index]["period"] if peak_index >= 0 else ""
        current_fit = (recent_avg / peak_ratio * 100.0) if peak_ratio > 0 else 0.0
        mean_ratio = sum(ratios) / len(ratios) if ratios else 0.0
        variance = (
            sum((value - mean_ratio) ** 2 for value in ratios) / len(ratios)
            if ratios else 0.0
        )
        volatility = math.sqrt(variance)
        seasonality_strength = (
            min(100.0, volatility / mean_ratio * 100.0) if mean_ratio > 0 else 0.0
        )
        if seasonality_strength >= 45:
            seasonality_label = "강함"
        elif seasonality_strength >= 25:
            seasonality_label = "보통"
        else:
            seasonality_label = "낮음"
        return {
            "available": True,
            "configured": True,
            "source": "NAVER API HUB 검색어 트렌드",
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "time_unit": "week",
            "peak": peak_ratio,
            "peak_period": peak_period,
            "latest": ratios[-1] if ratios else 0.0,
            "recent_average": round(recent_avg, 2),
            "momentum": round(momentum, 2),
            "seasonality_strength": round(seasonality_strength, 2),
            "seasonality_label": seasonality_label,
            "current_season_fit": round(current_fit, 2),
            "series": series,
        }
    except Exception as exc:
        return {
            "available": False,
            "configured": True,
            "source": "NAVER API HUB 검색어 트렌드",
            "reason": str(exc)[:300],
            "series": [],
        }


def _searchads_signature(timestamp: str, method: str, uri: str, secret: str) -> str:
    message = f"{timestamp}.{method.upper()}.{uri}".encode("utf-8")
    digest = hmac.new(secret.encode("utf-8"), message, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def _searchads_keyword_tool(keyword: str) -> dict[str, Any]:
    api_key = _env("NAVER_SEARCHADS_API_KEY", "NAVER_SEARCH_ADS_API_KEY")
    secret = _env("NAVER_SEARCHADS_SECRET_KEY", "NAVER_SEARCH_ADS_SECRET_KEY")
    customer = _env("NAVER_SEARCHADS_CUSTOMER_ID", "NAVER_SEARCH_ADS_CUSTOMER_ID")
    if not api_key or not secret or not customer:
        return {
            "available": False,
            "configured": False,
            "source": "NAVER 검색광고 키워드 도구",
            "reason": "검색광고 API KEY/SECRET/CUSTOMER_ID 미설정",
            "monthly_pc": 0,
            "monthly_mobile": 0,
            "monthly_total": 0,
            "related": [],
        }

    uri = "/keywordstool"
    query = urlencode({"hintKeywords": keyword, "showDetail": 1})
    timestamp = str(int(time.time() * 1000))
    headers = {
        "X-Timestamp": timestamp,
        "X-API-KEY": api_key,
        "X-Customer": customer,
        "X-Signature": _searchads_signature(timestamp, "GET", uri, secret),
    }
    try:
        payload = _json_request(
            "GET",
            f"https://api.searchad.naver.com{uri}?{query}",
            headers=headers,
        )
        rows = list((payload or {}).get("keywordList") or [])
        normalized = keyword.replace(" ", "").lower()
        exact = next(
            (
                row for row in rows
                if str(row.get("relKeyword") or "").replace(" ", "").lower() == normalized
            ),
            rows[0] if rows else {},
        )
        pc = _parse_count(exact.get("monthlyPcQcCnt"))
        mobile = _parse_count(exact.get("monthlyMobileQcCnt"))
        related = []
        for row in rows[:30]:
            rpc = _parse_count(row.get("monthlyPcQcCnt"))
            rmo = _parse_count(row.get("monthlyMobileQcCnt"))
            related.append({
                "keyword": str(row.get("relKeyword") or ""),
                "monthly_pc": rpc,
                "monthly_mobile": rmo,
                "monthly_total": rpc + rmo,
                "competition": str(row.get("compIdx") or ""),
                "monthly_avg_pc_clicks": float(row.get("monthlyAvePcClkCnt") or 0),
                "monthly_avg_mobile_clicks": float(row.get("monthlyAveMobileClkCnt") or 0),
            })
        related.sort(key=lambda row: row["monthly_total"], reverse=True)
        return {
            "available": True,
            "configured": True,
            "source": "NAVER 검색광고 키워드 도구",
            "monthly_pc": pc,
            "monthly_mobile": mobile,
            "monthly_total": pc + mobile,
            "competition": str(exact.get("compIdx") or ""),
            "related": related[:20],
        }
    except Exception as exc:
        return {
            "available": False,
            "configured": True,
            "source": "NAVER 검색광고 키워드 도구",
            "reason": str(exc)[:300],
            "monthly_pc": 0,
            "monthly_mobile": 0,
            "monthly_total": 0,
            "related": [],
        }


def _competition_score(value: Any) -> float:
    text = str(value or "").strip().lower()
    if text in {"낮음", "low", "낮다"}:
        return 100.0
    if text in {"중간", "medium", "보통"}:
        return 65.0
    if text in {"높음", "high", "높다"}:
        return 35.0
    return 50.0


def _score_keyword(
    datalab: dict[str, Any],
    keyword_tool: dict[str, Any],
    supplier_count: int,
) -> dict[str, Any]:
    monthly = int(keyword_tool.get("monthly_total") or 0)
    volume_score = min(100.0, (math.log10(monthly + 1) / 5.0) * 100.0)
    recent = float(datalab.get("recent_average") or 0.0)
    momentum = float(datalab.get("momentum") or 0.0)
    season_fit = float(datalab.get("current_season_fit") or recent or 0.0)
    trend_score = max(0.0, min(100.0, recent))
    momentum_score = max(0.0, min(100.0, 50.0 + momentum * 2.0))
    seasonality_score = max(0.0, min(100.0, season_fit))
    competition_score = _competition_score(keyword_tool.get("competition"))
    supply_score = min(100.0, supplier_count * 12.5)
    total = (
        volume_score * 0.30
        + trend_score * 0.20
        + momentum_score * 0.10
        + seasonality_score * 0.10
        + competition_score * 0.10
        + supply_score * 0.20
    )
    recommendation = (
        "우선 소싱 검토" if total >= 70
        else "조건부 테스트 소싱" if total >= 50
        else "관찰 후보"
    )
    return {
        "score": round(total, 1),
        "volume_score": round(volume_score, 1),
        "trend_score": round(trend_score, 1),
        "momentum_score": round(momentum_score, 1),
        "seasonality_score": round(seasonality_score, 1),
        "competition_score": round(competition_score, 1),
        "supply_score": round(supply_score, 1),
        "recommendation": recommendation,
        "method": (
            "월간검색량 30% + 최근관심도 20% + 상승추세 10% + "
            "현재 계절 적합도 10% + 광고 경쟁도 10% + 공급처 후보수 20%"
        ),
    }


def search_sourcing_intelligence(
    keyword: str,
    *,
    suppliers: list[str] | None = None,
    min_price: int = 3000,
    moq: int = 1,
    limit_per_supplier: int = 20,
    trend_days: int = 365,
) -> dict[str, Any]:
    keyword = str(keyword or "").strip()
    if not keyword:
        raise ValueError("검색어가 필요합니다.")

    supplier_items = search_all(
        keyword,
        limit_per_supplier=max(1, min(int(limit_per_supplier), 50)),
        min_price=max(0, int(min_price)),
        moq=max(1, int(moq)),
        suppliers=suppliers or None,
    )
    supplier_items.sort(
        key=lambda item: (
            float(item.supply_price or 0) <= 0,
            float(item.supply_price or 0),
            float(item.shipping_fee or 0),
        )
    )
    datalab = _datalab(keyword, days=trend_days)
    keyword_tool = _searchads_keyword_tool(keyword)
    score = _score_keyword(datalab, keyword_tool, len(supplier_items))

    base_costs = [
        float(item.supply_price or 0) + float(item.shipping_fee or 0)
        for item in supplier_items
        if float(item.supply_price or 0) + float(item.shipping_fee or 0) > 0
    ]
    cheapest_cost = min(base_costs, default=0.0)

    rows = []
    for item in supplier_items:
        base_cost = float(item.supply_price or 0) + float(item.shipping_fee or 0)
        target_margin = 0.36
        fee_rate = 0.105
        denominator = max(0.20, 1.0 - target_margin - fee_rate)
        suggested = int(math.ceil((base_cost / denominator) / 100.0) * 100) if base_cost > 0 else 0
        quality = (
            float(item.supplier_reliability or 0) * 0.40
            + float(item.fulfillment_rate or 0) * 0.30
            + max(0.0, 1.0 - float(item.stockout_rate or 0)) * 0.20
            + (0.10 if int(item.stock or 0) > 0 else 0.0)
        )
        cost_score = (
            min(100.0, cheapest_cost / base_cost * 100.0)
            if cheapest_cost > 0 and base_cost > 0 else 0.0
        )
        item_score = min(
            100.0,
            score["score"] * 0.60 + quality * 100.0 * 0.25 + cost_score * 0.15,
        )
        estimated_fee = suggested * fee_rate
        estimated_contribution = max(0.0, suggested - estimated_fee - base_cost)
        estimated_margin_rate = (
            estimated_contribution / suggested if suggested > 0 else 0.0
        )
        rows.append({
            "supplier_id": item.supplier_id,
            "supplier_name": SUPPLIER_LABELS.get(item.supplier_id, item.supplier_id),
            "source_id": item.raw_id,
            "source_url": item.raw_url,
            "name": item.name,
            "supply_price": float(item.supply_price or 0),
            "shipping_fee": float(item.shipping_fee or 0),
            "stock": int(item.stock or 0),
            "moq": int(item.moq or 1),
            "lead_time_days": int(item.lead_time_days or 0),
            "category": item.category,
            "brand": item.brand,
            "origin": item.origin,
            "image_url": (item.images or [""])[0] if item.images else "",
            "image_count": len(item.images or []),
            "detail_image_count": len(item.detail_images or []),
            "suggested_sale_price": suggested,
            "estimated_contribution_krw": round(estimated_contribution, 0),
            "estimated_margin_rate": round(estimated_margin_rate * 100.0, 2),
            "cost_score": round(cost_score, 1),
            "sourcing_score": round(item_score, 1),
        })

    return {
        "ok": True,
        "keyword": keyword,
        "providers": provider_status(),
        "datalab": datalab,
        "keyword_tool": keyword_tool,
        "score": score,
        "items": rows,
        "count": len(rows),
        "measurement_note": {
            "datalab": "조회기간 내 최고 검색 관심도를 100으로 둔 상대값입니다.",
            "keyword_tool": "최근 한 달 기준 PC/모바일 검색량과 연관 키워드를 사용합니다.",
            "purpose": "검색 규모·추세·계절성·광고 경쟁도·공급 가능성과 예상 마진을 함께 보고 소싱 우선순위를 정합니다.",
        },
        "marketplace_mutations_performed": 0,
        "supplier_mutations_performed": 0,
    }


def import_sourcing_item(
    source: str,
    source_id: str,
    sell_price: float,
    ai_enhance: bool = True,
) -> dict[str, Any]:
    return import_supplier_product(
        source=str(source or "").strip(),
        source_id=str(source_id or "").strip(),
        sell_price=float(sell_price),
        ai_enhance=bool(ai_enhance),
    )
