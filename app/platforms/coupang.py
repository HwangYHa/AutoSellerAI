"""쿠팡 Wing API 업로더 (HMAC-SHA256 인증)."""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
API = "https://api-gateway.coupang.com"

_VALID_DELIVERY_CODES = {
    "CJGLS", "LOGEN", "HANJIN", "KDEXP", "POST",
    "LOTTE", "ILYANG", "DAESIN", "CHUNIL", "REGISTPOST",
    "PANTOS", "GSI", "SLX", "EPOST",
}


def _normalize_delivery_code(code: str) -> str:
    c = (code or "").strip().upper()
    return c if c in _VALID_DELIVERY_CODES else "CJGLS"


def _plain_text(value: Any, limit: int = 4000) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


class CoupangOrderListError(RuntimeError):
    """A channel API query failed after some valid rows may have been read."""

    def __init__(self, orders: list[dict], failures: list[str]):
        self.orders = orders
        super().__init__("쿠팡 발주서 일부 조회 실패 · " + " / ".join(failures))


def _krw_amount(value: Any) -> int | None:
    try:
        if isinstance(value, dict):
            if value.get("currencyCode") not in (None, "", "KRW") or value.get("units") is None:
                return None
            amount = Decimal(str(value["units"])) + Decimal(str(value.get("nanos") or 0)) / 1_000_000_000
        elif value is None or value == "":
            return None
        else:
            amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0:
            return None
        return int(amount.to_integral_value(rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        return None


class CoupangUploader:
    def __init__(self, settings: Settings | None = None):
        s = settings or get_settings()
        self._settings = s
        self._access_key = (s.coupang_access_key or "").strip()
        self._secret_key = (s.coupang_secret_key or "").strip()
        self._vendor_id = (s.coupang_vendor_id or "").strip()
        self._vendor_user_id = (s.coupang_vendor_user_id or "").strip()
        self._outbound_code = str(s.coupang_outbound_shipping_place_code or "").strip()
        self._return_code = str(s.coupang_return_center_code or "").strip()
        self._return_zip = (s.coupang_return_zip_code or "").strip()
        self._return_addr = (s.coupang_return_address or "").strip()
        self._return_addr_detail = (s.coupang_return_address_detail or "").strip()
        self._contact = (s.coupang_company_contact_number or "").strip()
        self._return_charge = int(s.coupang_return_charge or 0)
        self._delivery_code = _normalize_delivery_code(s.coupang_delivery_company_code or "CJGLS")
        self._debug_credentials()

    def _debug_credentials(self) -> None:
        issues = []
        if not self._access_key:
            issues.append("COUPANG_ACCESS_KEY 미설정")
        if not self._secret_key:
            issues.append("COUPANG_SECRET_KEY 미설정")
        if not self._vendor_id:
            issues.append("COUPANG_VENDOR_ID 미설정")
        elif not self._vendor_id.startswith("A"):
            issues.append("COUPANG_VENDOR_ID 형식 확인 필요")
        if issues:
            logger.warning("쿠팡 자격증명 문제 감지: %s", " / ".join(issues))

    def _sign(self, method: str, path: str, query: str = "") -> dict:
        if not self._access_key or not self._secret_key:
            raise ValueError("쿠팡 API 키가 설정되지 않았습니다.")
        datetime_gmt = time.strftime("%y%m%dT%H%M%SZ", time.gmtime())
        message = datetime_gmt + method.upper() + path + query
        sig = hmac.new(self._secret_key.encode(), message.encode(), hashlib.sha256).hexdigest()
        auth = (
            f"CEA algorithm=HmacSHA256, access-key={self._access_key}, "
            f"signed-date={datetime_gmt}, signature={sig}"
        )
        return {"Authorization": auth, "Content-Type": "application/json;charset=UTF-8"}

    def _get(self, path: str) -> httpx.Response:
        parsed = urlparse(path)
        return httpx.get(f"{API}{path}", headers=self._sign("GET", parsed.path, parsed.query), timeout=15)

    def _post(self, path: str, body: dict) -> httpx.Response:
        clean_path = urlparse(path).path
        return httpx.post(f"{API}{path}", headers=self._sign("POST", clean_path, ""), json=body, timeout=30)

    def _put(self, path: str, body: dict) -> httpx.Response:
        clean_path = urlparse(path).path
        return httpx.put(f"{API}{path}", headers=self._sign("PUT", clean_path, ""), json=body, timeout=30)

    def _require_listing_settings(self) -> None:
        missing = []
        for label, value in (
            ("COUPANG_VENDOR_ID", self._vendor_id),
            ("COUPANG_VENDOR_USER_ID", self._vendor_user_id),
            ("COUPANG_OUTBOUND_SHIPPING_PLACE_CODE", self._outbound_code),
            ("COUPANG_RETURN_CENTER_CODE", self._return_code),
            ("COUPANG_RETURN_ZIP_CODE", self._return_zip),
            ("COUPANG_RETURN_ADDRESS", self._return_addr),
            ("COUPANG_COMPANY_CONTACT_NUMBER", self._contact),
        ):
            if not value or value == "0":
                missing.append(label)
        if missing:
            raise ValueError("쿠팡 상품등록 필수 설정 누락: " + ", ".join(missing))

    def _return_center_name(self) -> str:
        if self._return_code == "NO_RETURN_CENTERCODE":
            return "직접입력 반품지"
        path = (
            "/v2/providers/openapi/apis/api/v3/return/shipping-places/center-code"
            f"?returnCenterCodes={self._return_code}"
        )
        r = self._get(path)
        if r.status_code != 200:
            raise ValueError(f"쿠팡 반품지 조회 실패 HTTP {r.status_code}: {r.text[:200]}")
        data = r.json().get("data") or []
        if isinstance(data, list) and data:
            name = str(data[0].get("shippingPlaceName") or "").strip()
            if name:
                return name
        raise ValueError("쿠팡 반품지 이름을 조회하지 못했습니다. RETURN_CENTER_CODE를 확인하세요.")

    def _category_is_valid(self, display_category_code: str | int) -> bool:
        code = str(display_category_code or "").strip()
        if not code.isdigit():
            return False
        path = (
            "/v2/providers/seller_api/apis/api/v1/marketplace/meta/"
            f"display-categories/{code}/status"
        )
        r = self._get(path)
        if r.status_code != 200:
            return False
        try:
            raw = r.json()
        except Exception:
            return False
        api_code = str(raw.get("code") or "").upper() if isinstance(raw, dict) else ""
        return api_code == "SUCCESS" and raw.get("data") is True

    def _recommend_category(self, product: dict) -> tuple[str, str]:
        name = str(product.get("name") or "").strip()
        if not name:
            raise ValueError("쿠팡 카테고리 추천에 사용할 상품명이 없습니다.")
        description_parts = [
            str(product.get("category") or ""),
            _plain_text(product.get("detail_html"), 2500),
            str(product.get("origin") or ""),
            str(product.get("material") or ""),
        ]
        body: dict[str, Any] = {
            "productName": name[:200],
            "productDescription": " ".join(x for x in description_parts if x).strip()[:4000],
            "brand": str(product.get("brand") or "")[:100],
        }
        attributes: dict[str, str] = {}
        if product.get("origin"):
            attributes["제조국"] = str(product.get("origin"))[:100]
        if product.get("material"):
            attributes["소재/원재료"] = str(product.get("material"))[:200]
        if attributes:
            body["attributes"] = attributes

        path = "/v2/providers/openapi/apis/api/v1/categorization/predict"
        r = self._post(path, body)
        if r.status_code != 200:
            raise ValueError(f"쿠팡 카테고리 추천 실패 HTTP {r.status_code}: {r.text[:400]}")
        try:
            raw = r.json()
        except Exception as exc:
            raise ValueError(f"쿠팡 카테고리 추천 응답 파싱 실패: {exc}") from exc
        data = raw.get("data") if isinstance(raw, dict) else None
        if not isinstance(data, dict):
            raise ValueError(f"쿠팡 카테고리 추천 결과 없음: {str(raw)[:400]}")
        result_type = str(data.get("autoCategorizationPredictionResultType") or "").upper()
        code = str(data.get("predictedCategoryId") or "").strip()
        category_name = str(data.get("predictedCategoryName") or "").strip()
        if result_type != "SUCCESS" or not code.isdigit():
            comment = str(data.get("comment") or raw.get("message") or "추천 실패")
            raise ValueError(f"쿠팡 카테고리 추천 실패: {comment[:300]}")
        if not self._category_is_valid(code):
            raise ValueError(
                f"쿠팡이 추천한 노출카테고리({code}{' · ' + category_name if category_name else ''})가 현재 사용 불가합니다. "
                "카테고리 재추천 또는 Wing 카테고리 확인이 필요합니다."
            )
        return code, category_name

    def _resolve_display_category(self, product: dict) -> tuple[str, str]:
        explicit = str(
            product.get("display_category_code")
            or product.get("coupang_category_code")
            or product.get("category_code")
            or ""
        ).strip()
        category_field = str(product.get("category") or "").strip()
        if not explicit and category_field.isdigit():
            explicit = category_field

        if explicit:
            if self._category_is_valid(explicit):
                return explicit, ""
            logger.warning(
                "쿠팡 지정 카테고리 %s가 유효하지 않아 상품명 기반 추천으로 재선정합니다: %s",
                explicit,
                product.get("name"),
            )

        return self._recommend_category(product)

    @staticmethod
    def _contents(product: dict, images: list[str], detail_images: list[str]) -> list[dict]:
        contents: list[dict] = []
        for url in (detail_images or images):
            contents.append({
                "contentsType": "IMAGE_NO_SPACE",
                "contentDetails": [{"content": url, "detailType": "IMAGE"}],
            })
        html = str(product.get("detail_html") or "").strip()
        if html:
            contents.append({
                "contentsType": "HTML",
                "contentDetails": [{"content": html[:50000], "detailType": "TEXT"}],
            })
        if not contents:
            contents.append({
                "contentsType": "TEXT",
                "contentDetails": [{"content": str(product.get("name") or "상품정보"), "detailType": "TEXT"}],
            })
        return contents

    def _notices(self, product: dict) -> list[dict]:
        brand = str(product.get("brand") or "상세페이지 참조")
        origin = str(product.get("origin") or "상세페이지 참조")
        return [
            {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": "품명 및 모델명", "content": str(product.get("name") or "")[:100]},
            {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": "인증/허가 사항", "content": "해당없음"},
            {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": "제조국(원산지)", "content": origin},
            {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": "제조자(수입자)", "content": brand},
            {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": "소비자상담 관련 전화번호", "content": self._contact},
        ]

    @staticmethod
    def _build_items(product: dict, options_raw: list[dict], img_list: list[dict], notices: list[dict], contents: list[dict]) -> list[dict]:
        price = max(10, int(product["sell_price"]))
        # maximumBuyCount is a purchase-limit field, not inventory. Never use the
        # historical fabricated 999 fallback as a proxy for canonical stock.
        available_stock = max(0, int(product.get("stock", 0) or 0))
        maximum_buy_count = max(1, min(99, available_stock if available_stock > 0 else 1))
        seller_sku = str(product.get("sku") or "").strip()
        base_item: dict[str, Any] = {
            "originalPrice": price,
            "salePrice": price,
            "maximumBuyCount": maximum_buy_count,
            "maximumBuyForPerson": 0,
            "maximumBuyForPersonPeriod": 1,
            "outboundShippingTimeDay": 1,
            "unitCount": 1,
            "adultOnly": "EVERYONE",
            "taxType": "TAX",
            "parallelImported": "NOT_PARALLEL_IMPORTED",
            "overseasPurchased": "NOT_OVERSEAS_PURCHASED",
            "pccNeeded": False,
            "images": img_list,
            "notices": notices,
            "contents": contents,
            "certifications": [{"certificationType": "NOT_REQUIRED", "certificationCode": ""}],
            "offerCondition": "NEW",
            "offerDescription": "",
        }
        if not options_raw:
            return [{
                **base_item,
                **({"externalVendorSkuCode": seller_sku[:40]} if seller_sku else {}),
                "itemName": str(product["name"])[:150],
                "attributes": [{"attributeTypeName": "수량", "attributeValueName": "1개"}],
            }]
        opt = options_raw[0] if isinstance(options_raw[0], dict) else {}
        values = opt.get("values") or []
        if not values:
            return [{
                **base_item,
                **({"externalVendorSkuCode": seller_sku[:40]} if seller_sku else {}),
                "itemName": str(product["name"])[:150],
                "attributes": [{"attributeTypeName": "수량", "attributeValueName": "1개"}],
            }]
        items = []
        for index, value in enumerate(values[:200], start=1):
            option_name = str(opt.get("name") or "옵션")[:25]
            option_value = str(value)[:30]
            option_sku = f"{seller_sku[:34]}-{index}" if seller_sku else ""
            items.append({
                **base_item,
                **({"externalVendorSkuCode": option_sku[:40]} if option_sku else {}),
                "itemName": f"{str(product['name'])[:110]} {option_value}"[:150],
                "attributes": [{"attributeTypeName": option_name, "attributeValueName": option_value}],
            })
        return items

    def create_product(self, product: dict) -> dict:
        """Create a Coupang marketplace product after resolving a live valid category."""
        self._require_listing_settings()
        display_cat, display_cat_name = self._resolve_display_category(product)
        logger.info(
            "쿠팡 노출카테고리 결정 product=%s code=%s name=%s",
            str(product.get("name") or "")[:120],
            display_cat,
            display_cat_name or "(explicit)",
        )
        images = [u for u in product.get("images", []) if isinstance(u, str) and u.startswith("http")]
        detail_images = [u for u in product.get("detail_images", []) if isinstance(u, str) and u.startswith("http")]
        if not images:
            raise ValueError("쿠팡: 이미지 없음 (최소 1장 필요)")
        img_list = [
            {"imageOrder": i, "imageType": "REPRESENTATION" if i == 0 else "DETAIL", "vendorPath": u}
            for i, u in enumerate(images[:10])
        ]
        contents = self._contents(product, images, detail_images)
        notices = self._notices(product)
        items = self._build_items(product, product.get("options", []) or [], img_list, notices, contents)
        shipping_fee = max(0, int(product.get("shipping_fee", 3000) or 0))
        delivery_charge_type = "FREE" if shipping_fee == 0 else "NOT_FREE"
        return_name = self._return_center_name()
        body: dict[str, Any] = {
            "displayCategoryCode": int(display_cat),
            "sellerProductName": str(product["name"])[:100],
            "vendorId": self._vendor_id,
            "saleStartedAt": "2020-01-01T00:00:00",
            "saleEndedAt": "2099-12-31T23:59:59",
            "displayProductName": str(product["name"])[:100],
            "brand": str(product.get("brand") or "")[:100],
            "generalProductName": str(product["name"])[:100],
            "deliveryMethod": "SEQUENCIAL",
            "deliveryCompanyCode": self._delivery_code,
            "deliveryChargeType": delivery_charge_type,
            "deliveryCharge": shipping_fee,
            "freeShipOverAmount": 0,
            "deliveryChargeOnReturn": int(self._return_charge),
            "remoteAreaDeliverable": "N",
            "unionDeliveryType": "NOT_UNION_DELIVERY",
            "returnCenterCode": self._return_code,
            "returnChargeName": return_name,
            "companyContactNumber": self._contact,
            "returnZipCode": self._return_zip,
            "returnAddress": self._return_addr,
            "returnAddressDetail": self._return_addr_detail,
            "returnCharge": int(self._return_charge),
            "outboundShippingPlaceCode": int(self._outbound_code),
            "vendorUserId": self._vendor_user_id,
            "requested": True,
            "items": items,
            "manufacture": str(product.get("brand") or "상세페이지 참조")[:100],
        }
        path = "/v2/providers/seller_api/apis/api/v1/marketplace/seller-products"
        r = self._post(path, body)
        if r.status_code == 403:
            raise ValueError(f"쿠팡 IP 미화이트리스트 (서버 IP: {self._get_public_ip()})")
        if r.status_code not in (200, 201):
            raise ValueError(f"쿠팡 API {r.status_code}: {r.text[:600]}")
        raw = r.json()
        candidate: Any = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(candidate, dict):
            seller_product_id = candidate.get("sellerProductId") or candidate.get("data")
        else:
            seller_product_id = candidate
        if not seller_product_id:
            raise ValueError(f"쿠팡 상품등록 응답에서 sellerProductId를 찾지 못했습니다: {str(raw)[:500]}")
        return {
            "data": {
                "sellerProductId": str(seller_product_id),
                "displayCategoryCode": str(display_cat),
                "displayCategoryName": display_cat_name,
            },
            "raw": raw,
        }

    @staticmethod
    def _get_public_ip() -> str:
        try:
            return httpx.get("https://api.ipify.org", timeout=5).text.strip()
        except Exception:
            return "확인불가"

    ORDER_STATUSES = ("ACCEPT", "INSTRUCT", "DEPARTURE", "DELIVERING", "NONE_TRACKING", "FINAL_DELIVERY")

    @staticmethod
    def _order_rows(sheets: list, default_status: str) -> list[dict]:
        rows = []
        for sheet in sheets:
            order_id = str(sheet.get("orderId") or "")
            buyer = sheet.get("orderer") or sheet.get("buyer") or {}
            receiver = sheet.get("receiver") or {}
            box_id = str(sheet.get("shipmentBoxId") or "").strip()
            for item in sheet.get("orderItems") or []:
                vendor_id = str(item.get("vendorItemId") or "").strip()
                sequence = str(item.get("sequenceNo") or "").strip()
                item_id = str(item.get("orderItemId") or "").strip()
                if not item_id and box_id and vendor_id:
                    item_id = f"box:{box_id}:{vendor_id}:{sequence}"
                quantity = int(item.get("shippingCount") if item.get("shippingCount") is not None else 1)
                cancelled = int(item.get("cancelCount") or 0)
                held = int(item.get("holdCountForCancel") or 0)
                unit_price = _krw_amount(item.get("salesPrice"))
                if unit_price is None and quantity > 0:
                    total = _krw_amount(item.get("orderPrice"))
                    if total is not None and total % quantity == 0:
                        unit_price = total // quantity
                rows.append({
                    "orderId": order_id,
                    "orderItemId": item_id,
                    "vendorItemId": vendor_id,
                    "sellerProductId": str(item.get("sellerProductId") or ""),
                    "productName": item.get("vendorItemName") or item.get("productName") or item.get("sellerProductName") or "",
                    "quantity": quantity,
                    "salesPrice": unit_price,
                    "cancelled": quantity > 0 and cancelled >= quantity,
                    "requiresReview": held > 0 or cancelled > 0 or item.get("canceled") is True or unit_price is None,
                    "buyerName": buyer.get("name") or "",
                    "receiverName": receiver.get("name") or "",
                    "receiverAddr": f"{receiver.get('addr1') or ''} {receiver.get('addr2') or ''}".strip(),
                    "receiverPhone": receiver.get("safeNumber") or receiver.get("receiverNumber") or receiver.get("phone1") or "",
                    "shippingMessage": sheet.get("parcelPrintMessage") or receiver.get("shippingMessage") or "",
                    "orderedAt": sheet.get("orderedAt") or "",
                    "paidAt": sheet.get("paidAt") or "",
                    "status": sheet.get("status") or default_status,
                })
        return rows

    def list_order_window(self, start: datetime, end: datetime) -> list[dict]:
        """Read every page of each ordersheet status across a KST date range."""
        from datetime import timedelta, timezone
        from urllib.parse import urlencode

        kst = timezone(timedelta(hours=9))
        first_day = start.astimezone(kst).date()
        last_day = end.astimezone(kst).date()
        if not 0 <= (last_day - first_day).days <= 30:
            raise ValueError("쿠팡 주문 조회는 31일 이내여야 합니다.")
        path = f"/v2/providers/openapi/apis/api/v5/vendors/{self._vendor_id}/ordersheets"
        orders: dict[tuple[str, str], dict] = {}
        failures: list[str] = []
        for status in self.ORDER_STATUSES:
            params = {
                "createdAtFrom": f"{first_day.isoformat()}+09:00",
                "createdAtTo": f"{last_day.isoformat()}+09:00",
                "maxPerPage": "50",
                "status": status,
            }
            seen_tokens: set[str] = set()
            while True:
                try:
                    response = self._get(f"{path}?{urlencode(params, safe=':')}")
                    if response.status_code != 200:
                        failures.append(f"{status} HTTP {response.status_code}")
                        break
                    payload = response.json()
                    if str(payload.get("code")) != "200" or not isinstance(payload.get("data"), list):
                        failures.append(f"{status} 응답 형식 오류")
                        break
                except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                    failures.append(f"{status} 조회 또는 응답 오류")
                    break
                invalid_rows = 0
                for sheet in payload["data"]:
                    try:
                        for row in self._order_rows([sheet], status):
                            order_key = (row["orderId"], row["orderItemId"])
                            if not all(order_key):
                                invalid_rows += 1
                                continue
                            timestamp = row["paidAt"] or row["orderedAt"]
                            if timestamp:
                                observed = datetime.fromisoformat(timestamp)
                                if observed.tzinfo is None:
                                    observed = observed.replace(tzinfo=kst)
                                if not start <= observed <= end:
                                    continue
                            orders[order_key] = row
                    except (ValueError, TypeError, AttributeError):
                        invalid_rows += 1
                if invalid_rows:
                    failures.append(f"{status} 식별·형식 오류 {invalid_rows}건")
                token = str(payload.get("nextToken") or "")
                if not token:
                    break
                if token in seen_tokens:
                    failures.append(f"{status} 페이지 커서 반복")
                    break
                seen_tokens.add(token)
                params["nextToken"] = token
        if failures:
            raise CoupangOrderListError(list(orders.values()), failures)
        return list(orders.values())

    def get_orders(
        self,
        status: str = "ACCEPT",
        hours_back: int = 2,
        limit: int = 100,
        *,
        raise_on_error: bool = False,
    ) -> list[dict]:
        from datetime import datetime, timedelta, timezone
        from urllib.parse import quote, urlencode

        kst = timezone(timedelta(hours=9))
        now = datetime.now(kst)
        requested_minutes = max(60, int(hours_back) * 60)
        window_minutes = min(requested_minutes, (24 * 60) - 1)
        start = now - timedelta(minutes=window_minutes)

        def _fmt(value: datetime) -> str:
            return value.isoformat(timespec="minutes")

        query = urlencode(
            [
                ("createdAtFrom", _fmt(start)),
                ("createdAtTo", _fmt(now)),
                ("searchType", "timeFrame"),
                ("status", str(status or "ACCEPT").strip().upper()),
            ],
            quote_via=quote,
            safe=":",
        )
        path = (
            f"/v2/providers/openapi/apis/api/v5/vendors/{self._vendor_id}/ordersheets"
            f"?{query}"
        )
        try:
            r = self._get(path)
            if r.status_code != 200:
                message = f"쿠팡 주문 수집 HTTP {r.status_code}: {r.text[:300]}"
                if raise_on_error:
                    raise ValueError(message)
                logger.warning("%s", message)
                return []

            sheets = r.json().get("data", []) or []
            return self._order_rows(sheets, status)[:max(1, int(limit))]
        except Exception as exc:
            if raise_on_error:
                raise
            logger.error("쿠팡 주문 수집 실패: %s", exc)
            return []

    def _upload_collected_order_invoice(
        self, order_id: str, order_item_id: str, delivery_company: str, invoice_number: str,
    ) -> dict:
        # This is called by the existing approval/outbox path. Validate the live
        # package before sending a single-line invoice so split orders stay safe.
        _, box_id, vendor_item_id, sequence = order_item_id.split(":", 3)
        order_number, box_number, vendor_number = int(order_id), int(box_id), int(vendor_item_id)
        path = f"/v2/providers/openapi/apis/api/v5/vendors/{self._vendor_id}/{order_number}/ordersheets"
        current = self._get(path)
        if current.status_code != 200:
            return {"ok": False, "error": f"쿠팡 배송 상태 확인 실패 HTTP {current.status_code}"}
        payload = current.json()
        sheets = payload.get("data") or []
        if str(payload.get("code")) != "200" or len(sheets) != 1:
            return {"ok": False, "error": "쿠팡 묶음배송 정보를 확인하세요."}
        sheet = sheets[0]
        items = sheet.get("orderItems") or []
        if (
            str(sheet.get("shipmentBoxId")) != box_id
            or len(items) != 1
            or str(items[0].get("vendorItemId")) != vendor_item_id
            or (sequence and str(items[0].get("sequenceNo") or "") != sequence)
            or sheet.get("splitShipping")
        ):
            return {"ok": False, "error": "쿠팡에서 묶음 또는 분리배송 정보와 주문 품목을 확인하세요."}
        if str(sheet.get("invoiceNumber") or "") == invoice_number:
            return {"ok": True, "data": {"already_registered": True}}
        if sheet.get("status") != "INSTRUCT" or any(
            items[0].get(flag) for flag in ("cancelCount", "holdCountForCancel", "canceled")
        ):
            return {"ok": False, "error": "쿠팡에서 상품준비중 상태와 취소 여부를 확인하세요."}
        path = f"/v2/providers/openapi/apis/api/v4/vendors/{self._vendor_id}/orders/invoices"
        response = self._post(path, {
            "vendorId": self._vendor_id,
            "orderSheetInvoiceApplyDtos": [{
                "shipmentBoxId": box_number,
                "orderId": order_number,
                "vendorItemId": vendor_number,
                "deliveryCompanyCode": delivery_company,
                "invoiceNumber": invoice_number,
                "splitShipping": False,
                "preSplitShipped": False,
                "estimatedShippingDate": "",
            }],
        })
        if response.status_code not in (200, 201):
            return {"ok": False, "error": f"쿠팡 송장 등록 실패 HTTP {response.status_code}"}
        raw = response.json()
        data = raw.get("data") or {}
        entries = data.get("responseList") or []
        if str(data.get("responseCode")) == "0" and len(entries) == 1 and entries[0].get("succeed") is True:
            return {"ok": True}
        return {"ok": False, "error": "쿠팡 송장 등록 결과를 Wing에서 확인하세요."}

    def register_shipment(self, order_id: str, order_item_id: str, delivery_company: str, invoice_number: str) -> dict:
        path = f"/v2/providers/openapi/apis/api/v4/vendors/{self._vendor_id}/orders/{order_id}/orderItems/{order_item_id}/shipments"
        try:
            if order_item_id.startswith("box:"):
                return self._upload_collected_order_invoice(order_id, order_item_id, delivery_company, invoice_number)
            r = self._post(path, {"deliveryCompanyCode": delivery_company, "invoiceNumber": invoice_number})
            if r.status_code in (200, 201): return {"ok": True, "data": r.json()}
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        except Exception as exc: return {"ok": False, "error": str(exc)}

    def update_vendor_item_stock(self, vendor_item_id: str, qty: int) -> dict:
        path = f"/v2/providers/seller_api/apis/api/v1/marketplace/vendor-items/{vendor_item_id}"
        try:
            r = httpx.patch(f"{API}{path}", headers=self._sign("PATCH", urlparse(path).path, ""), json={"maximumBuyCount": 99, "stockQuantity": qty}, timeout=15)
            return {"ok": True} if r.status_code in (200, 201) else {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        except Exception as exc: return {"ok": False, "error": str(exc)}

    def update_product_price(self, vendor_item_id: str, price: int) -> dict:
        path = f"/v2/providers/seller_api/apis/api/v1/marketplace/vendor-items/{vendor_item_id}"
        try:
            r = httpx.patch(f"{API}{path}", headers=self._sign("PATCH", urlparse(path).path, ""), json={"salePrice": price, "originalPrice": price}, timeout=15)
            return {"ok": True} if r.status_code in (200, 201) else {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        except Exception as exc: return {"ok": False, "error": str(exc)}

    def get_seller_product(self, seller_product_id: str) -> dict:
        path = f"/v2/providers/seller_api/apis/api/v1/marketplace/seller-products/{seller_product_id}"
        r = self._get(path)
        if r.status_code != 200:
            raise ValueError(f"쿠팡 상품조회 실패 HTTP {r.status_code}: {r.text[:300]}")
        return r.json().get("data", {})

    def list_seller_products(self, status: str = "", max_pages: int = 20, page_size: int = 50) -> list[dict]:
        results: list[dict] = []; next_token = ""
        for _ in range(max_pages):
            query = f"vendorId={self._vendor_id}&maxPerPage={page_size}"
            if status: query += f"&status={status}"
            if next_token: query += f"&nextToken={next_token}"
            r = self._get(f"/v2/providers/seller_api/apis/api/v1/marketplace/seller-products?{query}")
            if r.status_code != 200: raise ValueError(f"쿠팡 상품목록 조회 실패 HTTP {r.status_code}: {r.text[:300]}")
            data = r.json(); page_items = data.get("data", []) or []; results.extend(page_items); next_token = data.get("nextToken", "") or ""
            if not next_token or not page_items: break
        return results

    def get_current_price(self, seller_product_id: str) -> dict:
        """Return the live minimum item sale price for rollback/drift checks."""
        try:
            current = self.get_seller_product(seller_product_id)
            prices = [
                int(item.get("salePrice") or 0)
                for item in (current.get("items") or [])
                if int(item.get("salePrice") or 0) > 0
            ]
            if not prices:
                return {"ok": False, "error": "쿠팡 상품의 현재 판매가를 찾지 못했습니다."}
            return {"ok": True, "price": min(prices)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def update_price(self, seller_product_id: str, price: int) -> dict:
        """Update only item sale prices while preserving the seller product payload."""
        try:
            current = self.get_seller_product(seller_product_id)
        except Exception as exc:
            return {"ok": False, "error": f"현재 상품 조회 실패: {exc}"}
        new_price = max(10, int(price))
        items = current.get("items") or []
        if not items:
            return {"ok": False, "error": "쿠팡 상품에 가격을 수정할 item이 없습니다."}
        for item in items:
            item["salePrice"] = new_price
            original = int(item.get("originalPrice") or 0)
            if original < new_price:
                item["originalPrice"] = new_price
        try:
            r = self._put("/v2/providers/seller_api/apis/api/v1/marketplace/seller-products", current)
            if r.status_code in (200, 201):
                return {"ok": True, "price": new_price}
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def update_seller_product(self, seller_product_id: str, name: str | None = None, detail_html: str | None = None) -> dict:
        try:
            current = self.get_seller_product(seller_product_id)
        except Exception as exc:
            return {"ok": False, "error": f"현재 상품 조회 실패: {exc}"}
        if name:
            current["sellerProductName"] = name[:100]; current["displayProductName"] = name[:100]
            for item in current.get("items", []): item["itemName"] = name[:150]
        if detail_html:
            for item in current.get("items", []):
                item["contents"] = [{"contentsType": "HTML", "contentDetails": [{"content": detail_html[:50000], "detailType": "TEXT"}]}]
        try:
            r = self._put("/v2/providers/seller_api/apis/api/v1/marketplace/seller-products", current)
            if r.status_code in (200, 201): return {"ok": True}
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:300]}"}
        except Exception as exc: return {"ok": False, "error": str(exc)}


_uploader: CoupangUploader | None = None


def get_coupang_uploader() -> CoupangUploader:
    global _uploader
    settings = get_settings()
    if _uploader is None or _uploader._settings is not settings:
        _uploader = CoupangUploader(settings)
    return _uploader


def reset_coupang_uploader() -> None:
    global _uploader
    _uploader = None
