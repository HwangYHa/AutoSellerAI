"""오너클랜 판매사 API를 사용한 상품코드·상품명 검색."""
from __future__ import annotations

import logging
import re

from app.config import get_settings
from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct
from app.suppliers.ownerclan import get_ownerclan_client

logger = logging.getLogger(__name__)

_OWNERCLAN_KEY = re.compile(r"^[Ww][A-Za-z0-9]{5,}$")


class OwnerClanAdapter(BaseSupplierAdapter):
    supplier_id = "ownerclan"
    display_name = "오너클랜"

    def is_available(self) -> bool:
        s = get_settings()
        return bool((s.ownerclan_username or "").strip() and (s.ownerclan_password or "").strip())

    def search(self, keyword: str, page: int = 1, limit: int = 50,
               min_price: int = 3000, moq: int = 1) -> list[NormalizedProduct]:
        token = keyword.strip()
        if not token:
            return []
        if _OWNERCLAN_KEY.fullmatch(token):
            exact = self.get_product(token.upper())
            if exact:
                return [exact] if exact.supply_price >= min_price and exact.moq <= moq else []
        client = get_ownerclan_client()
        cursor = None
        for _ in range(max(1, page)):
            results = client.list_items(search=token, first=limit, after=cursor, min_price=min_price)
            paging = results["pageInfo"]
            if not paging.get("hasNextPage") and _ < page - 1:
                return []
            cursor = paging.get("endCursor")
        products = [self._normalize(edge["node"]) for edge in results["edges"]]
        return [product for product in products if product.supply_price >= min_price and product.moq <= moq]

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        try:
            raw = get_ownerclan_client().get_item(str(product_id).strip())
            if not raw:
                return None
            return self._normalize(raw)
        except Exception as exc:
            logger.warning("오너클랜 상품 조회 실패 [%s]: %s", product_id, exc)
            return None

    def _normalize(self, raw: dict) -> NormalizedProduct:
        options_raw = raw.get("options") or []
        prices: list[float] = []
        stocks: list[int] = []
        grouped: dict[str, list[str]] = {}

        for option in options_raw:
            try:
                price = float(option.get("price") or 0)
            except (TypeError, ValueError):
                price = 0.0
            if price > 0:
                prices.append(price)
            try:
                stocks.append(max(0, int(option.get("quantity") or 0)))
            except (TypeError, ValueError):
                pass
            for attr in option.get("optionAttributes") or []:
                name = str(attr.get("name") or "옵션").strip()
                value = str(attr.get("value") or "").strip()
                if value and value not in grouped.setdefault(name, []):
                    grouped[name].append(value)

        supply_price = min(prices) if prices else self._parse_price(raw.get("price"))
        options = [{"name": name, "values": values} for name, values in grouped.items() if values]
        key = str(raw.get("key") or "").strip()
        name = str(raw.get("name") or raw.get("model") or key).strip()

        return NormalizedProduct(
            supplier_id=self.supplier_id,
            raw_id=key,
            raw_url=f"https://ownerclan.com/V2/product/view.php?itemCode={key}" if key else "",
            name=name,
            supply_price=supply_price,
            retail_price=supply_price,
            moq=1,
            stock=sum(stocks) if stocks else 0,
            shipping_fee=self._parse_price(raw.get("shippingFee")),
            lead_time_days=3,
            category=str((raw.get("category") or {}).get("fullName") or ""),
            brand="",
            origin=str(raw.get("origin") or ""),
            material="",
            images=self._clean_images(raw.get("images") or []),
            detail_images=[],
            options=options,
            supplier_reliability=0.90,
            fulfillment_rate=0.90,
            avg_shipping_days=3.0,
            raw_data=raw,
        )
