"""도매의신 판매회원 API 및 상품 어댑터."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import get_settings
from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct

CATALOG = "https://data.domesin.com/API/v13"
SELLER = "https://domesin.com/API/v11"


class DomesinAPIError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        message = "도매의신 API 오류 " + code
        if code == "1103":
            message += " · 결제 결과 불명, 같은 주문을 다시 요청하기 전에 도매의신에서 확인"
        super().__init__(message)


class DomesinAdapter(BaseSupplierAdapter):
    supplier_id = "domesin"
    display_name = "도매의신"

    def is_available(self) -> bool:
        settings = get_settings()
        return bool(settings.domesin_api_key.strip() and settings.domesin_member_id.strip())

    def _request(
        self, endpoint: str, params: dict[str, Any], *, catalog: bool = False, form: bool = False,
    ) -> dict[str, Any]:
        if not self.is_available():
            raise ValueError("도매의신 판매회원 아이디와 API 키가 필요합니다.")
        settings = get_settings()
        payload = {**params, "m_id": settings.domesin_member_id.strip(), "api_key": settings.domesin_api_key.strip()}
        root = CATALOG if catalog else SELLER
        options = {"data": payload} if catalog or form else {"json": payload}
        response = httpx.post(f"{root}/{endpoint}.php", timeout=25, **options)
        if not response.is_success:
            raise DomesinAPIError(f"HTTP {response.status_code}")
        result = response.json()
        if not isinstance(result, dict) or result.get("code") != "0000":
            raise DomesinAPIError(str(result.get("code") or "응답 형식 오류") if isinstance(result, dict) else "응답 형식 오류")
        return result

    def list_new_products(self, start_date: str, **filters: Any) -> dict[str, Any]:
        return self._request("item_list", {"page": 1, **filters, "start_date": start_date}, catalog=True)

    def list_changed_products(self, start_date: str, **filters: Any) -> dict[str, Any]:
        return self._request("item_change_list", {"page": 1, "search": "N", **filters, "start_date": start_date}, catalog=True)

    def list_popular_products(self, *, page: int = 1, rows: int = 100) -> dict[str, Any]:
        return self._request("item_last_month_hit", {"page": page, "rows": rows}, catalog=True)

    def get_product_notices(self) -> list[dict]:
        return self._request("gosi_list", {}, catalog=True)["lists"]

    def get_origins(self) -> list[dict]:
        return self._request("country_list", {}, catalog=True)["lists"]

    def get_balance(self) -> dict[str, Any]:
        return self._request("my_cash", {}, form=True)

    def simulate_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("order_request_test", payload)

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("order", payload)

    def get_order(self, order_code: str) -> dict[str, Any]:
        return self._request("order_status", {"order_code": order_code})

    def cancel_order(self, order_code: str, order_list_code: int) -> dict[str, Any]:
        return self._request("order_cancel", {"order_code": order_code, "order_list_code": order_list_code})

    def list_inquiries(self, **filters: Any) -> dict[str, Any]:
        return self._request("seller_qna", {**filters, "action": "list"})

    def get_inquiry(self, inquiry_id: int) -> dict[str, Any]:
        return self._request("seller_qna", {"action": "view", "idx": inquiry_id})

    def answer_inquiry(self, inquiry_id: int, answer: str) -> dict[str, Any]:
        return self._request("seller_qna", {"action": "answer", "idx": inquiry_id, "a_content": answer})

    def write_inquiry(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("seller_qna", {**payload, "action": "write"})

    def _normalize(self, row: dict[str, Any]) -> NormalizedProduct:
        code = str(row["icode"])
        images = row.get("img") or []
        option_groups = []
        for line in str(row.get("select_option") or "").splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                option_groups.append({"name": line[1:-1], "values": []})
            elif line and option_groups:
                option_groups[-1]["values"].append(line.split("=", 1)[0])
        options = [group for group in option_groups if group["values"]]
        if not options and row.get("text_option"):
            options = [{"name": "입력 옵션", "values": []}]
        return NormalizedProduct(
            supplier_id=self.supplier_id,
            raw_id=code,
            name=str(row["iname"]),
            supply_price=self._parse_price(row.get("price")),
            retail_price=self._parse_price(row.get("price_consumer")),
            stock=int(self._parse_price(row.get("i_hold"))),
            shipping_fee=self._parse_price(row.get("delivery_amount")),
            category=str(row.get("pa_storefarm") or row.get("cid") or ""),
            brand=str(row.get("brand") or row.get("ibrand") or ""),
            origin=str(row.get("icountry") or ""),
            images=self._clean_images([images] if isinstance(images, str) else images),
            detail_images=self._clean_images(re.findall(r"""<img\b[^>]*\bsrc=["']([^"']+)""", str(row.get("content") or ""), re.I)),
            options=options,
            raw_data=row,
        )

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        code = product_id.strip().upper()
        try:
            result = self._request("item_info", {"icode": code}, catalog=True)
        except DomesinAPIError as exc:
            if exc.code == "0015":
                return None
            raise
        return next((self._normalize(row) for row in result["items"] if str(row.get("icode")) == code), None)

    def search(self, keyword: str, page: int = 1, limit: int = 50,
               min_price: int = 3000, moq: int = 1) -> list[NormalizedProduct]:
        keyword = keyword.strip()
        if re.fullmatch(r"TS[0-9]+", keyword, re.I):
            item = self.get_product(keyword)
            return [item] if item and item.supply_price >= min_price else []
        # The seller API offers feeds, with no server-side keyword parameter.
        today = datetime.now(timezone(timedelta(hours=9))).date()
        result = self.list_new_products(str(today - timedelta(days=7)), page=page, rows=500)
        items = [self._normalize(row) for row in result["items"] if keyword.casefold() in str(row.get("iname", "")).casefold()]
        return [item for item in items if item.supply_price >= min_price][:limit]
