"""도매의신 공식 판매자 API 공급처 어댑터."""
from __future__ import annotations

import logging
import re
from typing import Any

from app.config import get_settings
from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct
from app.suppliers.domesin import get_domesin_client

logger = logging.getLogger(__name__)
_DOMESIN_CODE = re.compile(r"^TS[A-Za-z0-9_-]+$", re.IGNORECASE)


def _number(row: dict[str, Any], *keys: str) -> float:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            try:
                return float(str(value).replace(",", ""))
            except (TypeError, ValueError):
                pass
    return 0.0


def _integer(row: dict[str, Any], *keys: str, default: int = 0) -> int:
    return int(_number(row, *keys) or default)


def _string(row: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _images(row: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key, value in row.items():
        key_l = str(key).lower()
        if not any(token in key_l for token in ("image", "img", "thumb")):
            continue
        raw = value if isinstance(value, list) else [value]
        for item in raw:
            if isinstance(item, dict):
                item = item.get("url") or item.get("src") or ""
            text = str(item or "").strip()
            if text.startswith("//"):
                text = "https:" + text
            if text.startswith(("http://", "https://")) and text not in values:
                values.append(text)
    return values


class DomesinAdapter(BaseSupplierAdapter):
    supplier_id = "domesin"
    display_name = "도매의신"
    integration_mode = "official_api"

    def is_available(self) -> bool:
        s = get_settings()
        return bool(
            str(getattr(s, "domesin_api_key", "") or "").strip()
            and str(getattr(s, "domesin_member_id", "") or "").strip()
        )

    def capabilities(self) -> list[str]:
        return [
            "catalog_new_read",
            "catalog_changed_read",
            "detail_read",
            "order_simulate",
            "order_create",
            "order_status_read",
            "order_cancel",
            "balance_read",
            "qna_read",
            "qna_write",
        ]

    def test_connection(self) -> dict[str, Any]:
        return get_domesin_client().test_connection()

    def search(
        self,
        keyword: str,
        page: int = 1,
        limit: int = 50,
        min_price: int = 3000,
        moq: int = 1,
    ) -> list[NormalizedProduct]:
        try:
            key = str(keyword or "").strip()
            rows: list[dict[str, Any]]
            if _DOMESIN_CODE.match(key):
                item = get_domesin_client().get_item(key)
                rows = [item] if item else []
            else:
                rows = get_domesin_client().search_recent(key, limit=limit)
            out: list[NormalizedProduct] = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                normalized = self._normalize(row)
                if normalized.supply_price < float(min_price or 0):
                    continue
                if normalized.moq > max(1, int(moq)):
                    continue
                out.append(normalized)
                if len(out) >= max(1, int(limit)):
                    break
            return out
        except Exception as exc:
            logger.warning("도매의신 공식 API 검색 실패 [%s]: %s", keyword, exc)
            return []

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        try:
            row = get_domesin_client().get_item(str(product_id).strip())
            return self._normalize(row) if row else None
        except Exception as exc:
            logger.error("도매의신 상품 상세 조회 실패 [%s]: %s", product_id, exc)
            return None

    def _normalize(self, row: dict[str, Any]) -> NormalizedProduct:
        code = _string(row, "icode", "item_code", "code")
        name = _string(row, "iname", "name", "item_name", "title") or code
        supply_price = _number(row, "price", "supply_price", "supply_amount", "item_amount")
        shipping_fee = _number(row, "delivery_amount", "delivery_fee", "shipping_fee", "delivery_price")
        stock_value = None
        for key in ("stock", "stock_qty", "qty", "quantity", "i_stock"):
            if row.get(key) not in (None, ""):
                stock_value = _integer(row, key)
                break
        stock_known = stock_value is not None
        moq = max(1, _integer(row, "minimum_qty", "min_qty", "moq", default=1))
        images = _images(row)

        option_values: list[dict[str, Any]] = []
        options = row.get("options") or row.get("option") or []
        if isinstance(options, dict):
            options = [options]
        if isinstance(options, list):
            grouped: dict[str, list[str]] = {}
            for opt in options:
                if not isinstance(opt, dict):
                    continue
                for idx, key in enumerate(("option1", "option2"), start=1):
                    value = str(opt.get(key) or "").strip()
                    if value and value not in grouped.setdefault(f"옵션{idx}", []):
                        grouped[f"옵션{idx}"].append(value)
            option_values = [{"name": key, "values": values} for key, values in grouped.items()]

        return NormalizedProduct(
            supplier_id=self.supplier_id,
            raw_id=code,
            raw_url=f"https://domesin.com/item/{code}" if code else "",
            name=name,
            supply_price=supply_price,
            retail_price=_number(row, "consumer_price", "retail_price", "sell_price") or supply_price,
            moq=moq,
            stock=max(0, int(stock_value or 0)),
            shipping_fee=shipping_fee,
            lead_time_days=max(0, _integer(row, "lead_time", "delivery_days", default=3)),
            category=_string(row, "category_name", "category", "cid"),
            brand=_string(row, "ibrand", "brand"),
            origin=_string(row, "origin"),
            material=_string(row, "material"),
            images=self._clean_images(images[:10]),
            detail_images=self._clean_images(images[10:40]),
            options=option_values,
            supplier_reliability=0.90,
            fulfillment_rate=0.92,
            avg_shipping_days=3.0,
            raw_data={
                **row,
                "_mercantos": {
                    "source": "domesin",
                    "stock_known": stock_known,
                    "shipping_fee_known": any(
                        row.get(key) not in (None, "")
                        for key in ("delivery_amount", "delivery_fee", "shipping_fee", "delivery_price")
                    ),
                    "official_api": True,
                },
            },
        )
