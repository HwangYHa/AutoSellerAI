"""도매매 공급사 어댑터 (Layer 1).

[도매매 특성]
  - 직거래 구조: 도매매 → 판매자
  - MOQ 필드명: minimumQty
  - AI 가중치: 재고안정성(35%) + 발주성공률(30%) + 마진(35%)
  - 도매꾹·도매매 공용 Open API (market=supply)
"""
from __future__ import annotations

from app.suppliers.base import BaseSupplierAdapter, NormalizedProduct
from app.config import get_settings


class DomemaiAdapter(BaseSupplierAdapter):
    supplier_id = "domemai"
    display_name = "도매매"

    # ── AI 점수 가중치 ────────────────────────────────────────────────────────
    SCORE_WEIGHTS = {
        "stock_stability":   0.35,  # 재고 안정성 (수량·변동성)
        "fulfillment_rate":  0.30,  # 발주 성공률
        "margin":            0.35,  # 마진율
    }

    def is_available(self) -> bool:
        s = get_settings()
        return bool(s.domemai_api_key or s.domeggook_api_key)

    def search(self, keyword: str, page: int = 1, limit: int = 50,
               min_price: int = 3000, moq: int = 1) -> list[NormalizedProduct]:
        from app.suppliers.domeggook_openapi import search_products
        return search_products(
            keyword, page=page, limit=limit, min_price=min_price, max_moq=moq, market="supply",
        )

    def get_product(self, product_id: str) -> NormalizedProduct | None:
        from app.suppliers.domeggook_openapi import get_product
        return get_product(product_id, market="supply")
