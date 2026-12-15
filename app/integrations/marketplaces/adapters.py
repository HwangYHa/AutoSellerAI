"""Canonical Coupang and SmartStore adapters.

Existing low-level marketplace clients remain the source of API signing and payload
construction. These wrappers translate them into the Commerce OS port contract.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.os.ports import (
    ListingPublishCommand,
    ListingPublishResult,
    MarketplaceMutationResult,
    MarketplacePriceResult,
)
from app.platforms.coupang import get_coupang_uploader
from app.platforms.smartstore import get_smartstore_uploader


def _mutation_result(raw: dict[str, Any], *, canonical_product_id: str = "") -> MarketplaceMutationResult:
    ok = bool(raw.get("ok"))
    return MarketplaceMutationResult(
        ok=ok,
        canonical_product_id=str(
            raw.get("origin_product_no")
            or raw.get("canonical_product_id")
            or canonical_product_id
            or ""
        ),
        raw=dict(raw),
        error="" if ok else str(raw.get("error") or "marketplace mutation failed"),
    )


class CoupangMarketplaceAdapter:
    platform = "coupang"

    def __init__(self, *, account_key: str = "default") -> None:
        self.account_key = str(account_key or "default")
        self.client = get_coupang_uploader()

    def publish(self, command: ListingPublishCommand) -> ListingPublishResult:
        try:
            raw = self.client.create_product(dict(command.payload))
            external_id = str((raw.get("data") or {}).get("sellerProductId") or "")
            return ListingPublishResult(
                ok=bool(external_id),
                external_product_id=external_id,
                raw=raw,
                error="" if external_id else "쿠팡 sellerProductId가 응답에 없습니다.",
            )
        except Exception as exc:
            return ListingPublishResult(ok=False, error=str(exc))

    def collect_orders(self, *, hours_back: int = 24, limit: int = 100) -> list[dict[str, Any]]:
        return self.client.get_orders(hours_back=max(1, int(hours_back)), limit=max(1, int(limit)))

    def validate_readonly_credentials(self, *, limit: int = 1) -> list[dict[str, Any]]:
        return self.client.get_orders(
            hours_back=24,
            limit=max(1, min(int(limit), 1)),
            raise_on_error=True,
        )

    def get_current_price(self, external_product_id: str) -> MarketplacePriceResult:
        raw = self.client.get_current_price(str(external_product_id))
        return MarketplacePriceResult(
            ok=bool(raw.get("ok")),
            price_krw=int(raw.get("price") or 0),
            canonical_product_id=str(external_product_id),
            raw=dict(raw),
            error="" if raw.get("ok") else str(raw.get("error") or "쿠팡 현재가 조회 실패"),
        )

    def update_price(self, external_product_id: str, price_krw: int) -> MarketplaceMutationResult:
        return _mutation_result(
            self.client.update_price(str(external_product_id), max(10, int(price_krw))),
            canonical_product_id=str(external_product_id),
        )

    def update_stock(
        self,
        external_product_id: str,
        quantity: int,
        *,
        external_item_id: str = "",
    ) -> MarketplaceMutationResult:
        qty = max(0, int(quantity))
        if external_item_id:
            return _mutation_result(
                self.client.update_vendor_item_stock(str(external_item_id), qty),
                canonical_product_id=str(external_product_id),
            )
        try:
            product = self.client.get_seller_product(str(external_product_id))
            items = product.get("items") or []
            results: list[dict[str, Any]] = []
            for item in items:
                vendor_item_id = str(item.get("vendorItemId") or item.get("sellerProductItemId") or "")
                if not vendor_item_id:
                    continue
                result = self.client.update_vendor_item_stock(vendor_item_id, qty)
                results.append({"external_item_id": vendor_item_id, **result})
            ok = bool(results) and all(bool(row.get("ok")) for row in results)
            return MarketplaceMutationResult(
                ok=ok,
                canonical_product_id=str(external_product_id),
                raw={"items": results},
                error="" if ok else "쿠팡 일부 또는 전체 옵션 재고 변경 실패",
            )
        except Exception as exc:
            return MarketplaceMutationResult(ok=False, error=str(exc))

    def register_tracking(
        self,
        external_order_id: str,
        external_order_item_id: str,
        delivery_company: str,
        tracking_number: str,
    ) -> MarketplaceMutationResult:
        return _mutation_result(
            self.client.register_shipment(
                str(external_order_id),
                str(external_order_item_id),
                str(delivery_company),
                str(tracking_number),
            )
        )


class SmartStoreMarketplaceAdapter:
    platform = "smartstore"

    def __init__(self, *, account_key: str = "default") -> None:
        self.account_key = str(account_key or "default")
        self.client = get_smartstore_uploader()

    def publish(self, command: ListingPublishCommand) -> ListingPublishResult:
        try:
            raw = self.client.create_product(dict(command.payload))
            external_id = str(raw.get("originProductNo") or raw.get("channelProductNo") or "")
            return ListingPublishResult(
                ok=bool(external_id),
                external_product_id=external_id,
                raw=raw,
                error="" if external_id else "스마트스토어 originProductNo가 응답에 없습니다.",
            )
        except Exception as exc:
            return ListingPublishResult(ok=False, error=str(exc))

    def collect_orders(self, *, hours_back: int = 24, limit: int = 100) -> list[dict[str, Any]]:
        from datetime import timezone
        kst = timezone(timedelta(hours=9))
        now = datetime.now(kst)
        start = now - timedelta(hours=max(1, int(hours_back)))
        return self.client.get_orders(
            from_date=start.isoformat(timespec="milliseconds"),
            to_date=now.isoformat(timespec="milliseconds"),
            limit=max(1, int(limit)),
        )

    def validate_readonly_credentials(self, *, limit: int = 1) -> list[dict[str, Any]]:
        from datetime import timezone
        kst = timezone(timedelta(hours=9))
        now = datetime.now(kst)
        start = now - timedelta(hours=24)
        return self.client.get_orders(
            from_date=start.isoformat(timespec="milliseconds"),
            to_date=now.isoformat(timespec="milliseconds"),
            limit=max(1, min(int(limit), 1)),
            raise_on_error=True,
        )

    def get_current_price(self, external_product_id: str) -> MarketplacePriceResult:
        raw = self.client.get_current_price(str(external_product_id))
        return MarketplacePriceResult(
            ok=bool(raw.get("ok")),
            price_krw=int(raw.get("price") or 0),
            canonical_product_id=str(raw.get("origin_product_no") or external_product_id),
            raw=dict(raw),
            error="" if raw.get("ok") else str(raw.get("error") or "스마트스토어 현재가 조회 실패"),
        )

    def update_price(self, external_product_id: str, price_krw: int) -> MarketplaceMutationResult:
        return _mutation_result(
            self.client.update_price(str(external_product_id), max(10, int(price_krw))),
            canonical_product_id=str(external_product_id),
        )

    def update_stock(
        self,
        external_product_id: str,
        quantity: int,
        *,
        external_item_id: str = "",
    ) -> MarketplaceMutationResult:
        return _mutation_result(
            self.client.update_stock(
                str(external_product_id),
                str(external_item_id or ""),
                max(0, int(quantity)),
            ),
            canonical_product_id=str(external_product_id),
        )

    def register_tracking(
        self,
        external_order_id: str,
        external_order_item_id: str,
        delivery_company: str,
        tracking_number: str,
    ) -> MarketplaceMutationResult:
        return _mutation_result(
            self.client.dispatch_product_order(
                str(external_order_item_id),
                str(delivery_company),
                str(tracking_number),
            )
        )
