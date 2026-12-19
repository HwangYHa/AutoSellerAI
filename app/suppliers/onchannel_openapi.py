"""온채널 판매사 OpenAPI (Bearer 인증)."""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from app.config import get_settings
from app.suppliers.base import NormalizedProduct

API = "https://api.onch3.co.kr/openapi"


class OnchannelOpenAPI:
    def is_available(self) -> bool:
        return bool(get_settings().onchannel_openapi_token.strip())

    def _request(self, path: str, *, params: dict | None = None, body: dict | None = None) -> Any:
        token = get_settings().onchannel_openapi_token.strip()
        if not token:
            raise ValueError("온채널 판매사 Open API 토큰이 필요합니다.")
        response = httpx.request(
            "POST" if body is not None else "GET",
            f"{API}/{path}",
            params=params,
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        if not response.is_success:
            raise RuntimeError(f"온채널 Open API HTTP {response.status_code}")
        data = response.json()
        if not isinstance(data, dict) or data.get("status") != 200 or "result" not in data:
            raise RuntimeError("온채널 Open API 응답을 확인할 수 없습니다.")
        return data["result"]

    def get_categories(self) -> Any:
        return self._request("common/category")

    def check_forbidden_words(self, keywords: str, category: str = "") -> Any:
        params = {"keywords": keywords}
        if category:
            params["category"] = category
        return self._request("common/forbidden/words", params=params)

    def get_product_notices(self) -> Any:
        return self._request("common/gosi")

    def get_certification_types(self) -> Any:
        return self._request("common/kc")

    def get_balance(self) -> Any:
        return self._request("common/member/point")

    def list_products(self, *, page: int = 1, page_size: int = 100, status: int | None = None) -> dict:
        params = {"page": page, "page_size": page_size}
        if status is not None:
            params["status"] = status
        return self._request("seller/product", params=params)

    def get_product(self, product_code: str) -> NormalizedProduct:
        raw = self._request(f"seller/product/{quote(product_code, safe='')}")
        prices = [o["option_price"] for o in raw.get("options", []) if o.get("option_sec") == 1 and o.get("option_price") is not None]
        return NormalizedProduct(
            supplier_id="onchannel",
            raw_id=str(raw["prd_code"]),
            name=str(raw.get("product_nm") or raw.get("subject") or ""),
            supply_price=min(prices, default=0),
            category=str(raw.get("cate_fourth") or raw.get("cate_first") or ""),
            images=[raw[k] for k in ("img_url", "img_nm_550", "img_nm_300", "img_nm_130") if raw.get(k)],
            options=[{"name": "옵션", "values": [str(o["option_nm"]) for o in raw["options"] if o.get("option_nm")]}] if raw.get("options") else [],
            raw_data=raw,
        )

    def request_product_sale(self, product_code: str) -> Any:
        return self._request("seller/product/apply", body={"prd_code": product_code})

    def list_orders(self, start_at: str, end_at: str, *, page: int = 1, page_size: int = 100, status: str = "") -> dict:
        params = {"page": page, "page_size": page_size, "start_at": start_at, "end_at": end_at}
        if status:
            params["status"] = status
        return self._request("seller/order", params=params)

    def get_order(self, order_code: str) -> dict:
        return self._request(f"seller/order/{quote(order_code, safe='')}")

    def create_order(self, payload: dict[str, Any]) -> dict:
        return self._request("seller/order/regist", body=payload)


onchannel_openapi = OnchannelOpenAPI()
