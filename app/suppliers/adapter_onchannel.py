"""온채널 공급처 어댑터.

공식 OpenAPI Bearer JWT가 있으면 공식 판매사 API를 우선 사용한다.
기존 로그인 기반 연동은 호환성 fallback으로만 유지한다.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct
from app.suppliers.onchannel_openapi import get_onchannel_openapi_client

logger = logging.getLogger(__name__)


class OnchanelAdapter(BaseSupplierAdapter):
    supplier_id = "onchannel"
    display_name = "온채널"
    integration_mode = "official_openapi_or_legacy"

    SCORE_WEIGHTS = {
        "supplier_reliability": 0.30,
        "lead_time": 0.25,
        "stockout_rate": 0.25,
        "margin": 0.20,
    }

    def is_available(self) -> bool:
        s = get_settings()
        return bool(
            str(getattr(s, "onchannel_api_token", "") or "").strip()
            or (str(s.onchannel_login_id or "").strip() and str(s.onchannel_login_pw or "").strip())
        )

    def capabilities(self) -> list[str]:
        s = get_settings()
        official = bool(str(getattr(s, "onchannel_api_token", "") or "").strip())
        if official:
            return [
                "category_read",
                "forbidden_words_read",
                "gosi_read",
                "kc_read",
                "balance_read",
                "search",
                "detail_read",
                "order_read",
                "order_create",
            ]
        return ["search", "detail_read", "approval_legacy"]

    def test_connection(self) -> dict[str, Any]:
        s = get_settings()
        if str(getattr(s, "onchannel_api_token", "") or "").strip():
            return get_onchannel_openapi_client().test_connection()
        if not (str(s.onchannel_login_id or "").strip() and str(s.onchannel_login_pw or "").strip()):
            return {"ok": False, "error": "온채널 OpenAPI 토큰/로그인 자격증명 미설정"}
        # Legacy login is configured, but don't claim official API connectivity.
        try:
            from app.suppliers.onchannel import search as legacy_search
            legacy_search("생활", limit=1)
            return {
                "ok": True,
                "api": "legacy-login",
                "legacy": True,
                "message": "기존 로그인 연동 성공 · 공식 ONCHANNEL_API_TOKEN 설정 권장",
            }
        except Exception as exc:
            return {"ok": False, "legacy": True, "error": str(exc)[:500]}

    def search(
        self,
        keyword: str,
        page: int = 1,
        limit: int = 50,
        min_price: int = 3000,
        moq: int = 1,
    ) -> list[NormalizedProduct]:
        s = get_settings()
        if str(getattr(s, "onchannel_api_token", "") or "").strip():
            try:
                rows = get_onchannel_openapi_client().search_products(keyword, limit=limit)
                results: list[NormalizedProduct] = []
                for row in rows:
                    code = str(row.get("product_code") or row.get("prd_code") or "").strip()
                    detail = get_onchannel_openapi_client().get_product(code) if code else None
                    if not detail:
                        continue
                    item = self._from_official(detail)
                    if item.supply_price < float(min_price or 0) or item.moq > max(1, int(moq)):
                        continue
                    results.append(item)
                return results
            except Exception as exc:
                logger.warning("온채널 공식 OpenAPI 검색 실패 [%s]: %s", keyword, exc)
                return []
        return self._legacy_search(keyword, limit=limit, min_price=min_price, moq=moq)

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        s = get_settings()
        if str(getattr(s, "onchannel_api_token", "") or "").strip():
            try:
                row = get_onchannel_openapi_client().get_product(product_id)
                return self._from_official(row) if row else None
            except Exception as exc:
                logger.error("온채널 공식 OpenAPI 상세 조회 실패 [%s]: %s", product_id, exc)
                return None
        try:
            from app.suppliers.onchannel import get_product
            item = get_product(product_id)
            return self._from_legacy(item) if item else None
        except Exception as exc:
            logger.error("온채널 레거시 상세 조회 실패 [%s]: %s", product_id, exc)
            return None

    def _legacy_search(self, keyword: str, *, limit: int, min_price: int, moq: int) -> list[NormalizedProduct]:
        try:
            from app.suppliers.onchannel import search as raw_search
            rows = raw_search(keyword=keyword, limit=limit)
        except Exception as exc:
            logger.warning("온채널 레거시 검색 실패 [%s]: %s", keyword, exc)
            return []
        out: list[NormalizedProduct] = []
        for row in rows:
            item = self._from_legacy(row)
            if item.supply_price >= float(min_price or 0) and item.moq <= max(1, int(moq)):
                out.append(item)
        return out

    def _from_legacy(self, item: Any) -> NormalizedProduct:
        moq = max(1, int(getattr(item, "moq", 1) or 1))
        category = str(getattr(item, "category", "") or "")
        stockout_rate = _estimate_stockout_rate(category)
        return NormalizedProduct(
            supplier_id=self.supplier_id,
            raw_id=str(item.source_id),
            raw_url=str(item.source_url),
            name=str(item.name),
            supply_price=float(item.supply_price or 0),
            retail_price=float(getattr(item, "retail_price", 0) or item.supply_price or 0),
            moq=moq,
            stock=max(0, int(getattr(item, "stock", 0) or 0)),
            shipping_fee=float(getattr(item, "shipping_fee", 0) or 0),
            lead_time_days=max(0, int(getattr(item, "lead_time_days", 4) or 4)),
            category=category,
            brand=str(getattr(item, "brand", "") or ""),
            origin=str(getattr(item, "origin", "") or ""),
            material=str(getattr(item, "material", "") or ""),
            images=self._clean_images(getattr(item, "images", []) or []),
            detail_images=self._clean_images(getattr(item, "detail_images", []) or []),
            options=self._normalize_options(getattr(item, "options", []) or []),
            supplier_reliability=_estimate_supplier_reliability(category),
            stockout_rate=stockout_rate,
            fulfillment_rate=0.88,
            avg_shipping_days=4.0,
            raw_data={"source": "onchannel", "integration": "legacy-login", "buyCnt": moq},
        )

    def _from_official(self, row: dict[str, Any]) -> NormalizedProduct:
        code = str(row.get("prd_code") or row.get("product_code") or "").strip()
        name = str(row.get("product_nm") or row.get("name") or code).strip()
        options_raw = row.get("options") or []
        options_raw = options_raw if isinstance(options_raw, list) else []
        active = [x for x in options_raw if isinstance(x, dict) and int(x.get("option_sec") or 1) == 1]
        prices = [int(x.get("option_price") or 0) for x in active if int(x.get("option_price") or 0) >= 0]
        stocks = [int(x.get("amount") or 0) for x in active]
        supply_price = min(prices) if prices else int(
            row.get("supply_price") or row.get("price") or row.get("option_price") or 0
        )
        stock = sum(max(0, value) for value in stocks) if stocks else 0
        shipping_fee = int(
            row.get("trans_price") or row.get("delivery_price") or row.get("shipping_fee") or 0
        )
        option_values = [
            {"name": "옵션", "values": [str(x.get("option_nm") or "") for x in active if x.get("option_nm")]}
        ] if active else []
        category = str(row.get("category_nm") or row.get("category") or "").strip()
        return NormalizedProduct(
            supplier_id=self.supplier_id,
            raw_id=code,
            raw_url=f"https://www.onch3.co.kr/goods_detail.html?product_no={code}" if code else "",
            name=name,
            supply_price=float(supply_price),
            retail_price=float(row.get("recom_cus_price") or supply_price or 0),
            moq=max(1, int(row.get("buyCnt") or row.get("buy_cnt") or 1)),
            stock=stock,
            shipping_fee=float(shipping_fee),
            lead_time_days=4,
            category=category,
            brand=str(row.get("brand_nm") or row.get("brand") or ""),
            origin=str(row.get("origin") or ""),
            material=str(row.get("material") or ""),
            images=[],
            detail_images=[],
            options=option_values,
            supplier_reliability=_estimate_supplier_reliability(category),
            stockout_rate=_estimate_stockout_rate(category),
            fulfillment_rate=0.88,
            avg_shipping_days=4.0,
            raw_data={
                **row,
                "_mercantos": {
                    "source": "onchannel",
                    "integration": "official_openapi",
                    "stock_known": bool(active),
                    "official_api": True,
                },
            },
        )


_STOCKOUT_BY_CATEGORY = {
    "패션": 0.20, "의류": 0.20, "신발": 0.18,
    "전자": 0.10, "주방": 0.08, "생활": 0.07,
    "뷰티": 0.12, "식품": 0.05, "완구": 0.15,
}
_RELIABILITY_BY_CATEGORY = {
    "전자": 0.85, "주방": 0.90, "생활": 0.88,
    "패션": 0.75, "의류": 0.75, "뷰티": 0.82,
    "식품": 0.92, "완구": 0.78,
}


def _estimate_stockout_rate(category: str) -> float:
    for key, rate in _STOCKOUT_BY_CATEGORY.items():
        if key in (category or ""):
            return rate
    return 0.12


def _estimate_supplier_reliability(category: str) -> float:
    for key, rel in _RELIABILITY_BY_CATEGORY.items():
        if key in (category or ""):
            return rel
    return 0.80
