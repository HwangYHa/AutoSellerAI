"""도매매 공급처 어댑터.

도매매는 도매꾹과 동일한 공식 Open API KEY/endpoint를 사용한다.
별도의 미문서 REST endpoint나 웹스크래핑을 사용하지 않는다.
"""
from __future__ import annotations

import logging
from typing import Any

from app.config import get_settings
from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct
from app.suppliers.domeggook_openapi import (
    get_product as get_market_product,
    search_products,
    test_connection as test_domeggook_connection,
)

logger = logging.getLogger(__name__)


def _as_domemai(item: NormalizedProduct) -> NormalizedProduct:
    item.supplier_id = "domemai"
    raw = dict(item.raw_data or {})
    raw["_mercantos"] = {
        **(raw.get("_mercantos") or {}),
        "source": "domemai",
        "market": "supply",
        "official_api": True,
    }
    item.raw_data = raw
    return item


class DomemaiAdapter(BaseSupplierAdapter):
    supplier_id = "domemai"
    display_name = "도매매"
    integration_mode = "official_domeggook_openapi"

    SCORE_WEIGHTS = {
        "stock_stability": 0.35,
        "fulfillment_rate": 0.30,
        "margin": 0.35,
    }

    def is_available(self) -> bool:
        s = get_settings()
        # 공식 문서상 도매꾹/도매매는 같은 회원/OPEN API KEY 체계를 사용.
        return bool(str(s.domemai_api_key or s.domeggook_api_key or "").strip())

    def capabilities(self) -> list[str]:
        s = get_settings()
        private_ready = bool(
            str(s.domeggook_api_key or "").strip()
            and str(s.domeggook_user_id or "").strip()
            and str(s.domeggook_password or "").strip()
        )
        caps = ["search", "detail_read"]
        if private_ready:
            caps += [
                "order_read",
                "order_create_private",
                "order_cancel_private",
                "tracking_private",
                "catalog_change_read_private",
                "catalog_sync_private",
            ]
        return caps

    def test_connection(self) -> dict[str, Any]:
        # DOMEMAI_API_KEY가 별도로 있으면 공식 공용 client가 settings의 DOMEGGOOK key만
        # 참조하지 않도록 연결 여부 자체는 key presence + 도매꾹 공용 검증을 사용한다.
        s = get_settings()
        if not str(s.domemai_api_key or s.domeggook_api_key or "").strip():
            return {"ok": False, "error": "도매매 Open API KEY 미설정"}
        if str(s.domeggook_api_key or "").strip():
            result = test_domeggook_connection(api_key=str(s.domemai_api_key or s.domeggook_api_key or ""))
            return {**result, "market": "supply"}
        return {
            "ok": True,
            "configured_only": True,
            "market": "supply",
            "message": "DOMEMAI_API_KEY 설정됨 · DOMEGGOOK_API_KEY 공용키 검증 권장",
        }

    def search(
        self,
        keyword: str,
        page: int = 1,
        limit: int = 50,
        min_price: int = 3000,
        moq: int = 1,
    ) -> list[NormalizedProduct]:
        try:
            rows = search_products(
                keyword,
                page=page,
                limit=limit,
                min_price=min_price,
                max_moq=moq,
                market="supply",
                api_key=str(get_settings().domemai_api_key or get_settings().domeggook_api_key or ""),
            )
            return [_as_domemai(row) for row in rows]
        except Exception as exc:
            logger.warning("도매매 공식 API 검색 실패 [%s]: %s", keyword, exc)
            return []

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        try:
            s = get_settings()
            item = get_market_product(
                product_id,
                preferred_market="supply",
                api_key=str(s.domemai_api_key or s.domeggook_api_key or ""),
            )
            return _as_domemai(item) if item else None
        except Exception as exc:
            logger.error("도매매 공식 API 상세 조회 실패 [%s]: %s", product_id, exc)
            return None
