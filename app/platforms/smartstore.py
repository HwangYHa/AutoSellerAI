"""네이버 스마트스토어 Commerce API 업로더.

인증: bcrypt 서명 (client_id + timestamp → bcrypt hash → base64)
이미지: 외부 URL 다운로드 → Naver CDN 업로드 (/v1/product-images/upload)
"""
from __future__ import annotations
import base64
import io
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
API = "https://api.commerce.naver.com/external"

ORIGIN_CODES = {
    "중국": "0200037", "일본": "0200036", "미국": "0204000",
    "베트남": "0200014", "한국": "0100000", "기타해외": "0200000",
    "인도네시아": "0200013", "태국": "0200015", "홍콩": "0200035",
    "대만": "0200038", "캐나다": "0204001", "영국": "0203001",
    "독일": "0203002", "프랑스": "0203003", "이탈리아": "0203004",
}

CATEGORY_MAP = {
    "러닝/캐미솔": "50000803", "이너웨어": "50000803",
    "티셔츠": "50000803", "여성의류": "50000803",
    "의류": "50000803", "패션": "50000803",
    "홈웨어": "50000803", "잠옷": "50000803",
    "원피스": "50000803", "블라우스": "50000803",
    "레깅스": "50000803", "바지": "50000803",
    "스포츠": "50005505",
    "생활": "50005804", "주방": "50001966",
    "뷰티": "50000140", "화장품": "50000140",
    "식품": "50000641",
}

_SS_FORBIDDEN = str.maketrans({",": " ", "/": " ", "|": " ", ";": " ", '"': "", "'": ""})


def _clean_option_value(v: str) -> str:
    cleaned = str(v).translate(_SS_FORBIDDEN).strip()
    while "  " in cleaned:
        cleaned = cleaned.replace("  ", " ")
    return cleaned[:50]


def normalize_commerce_secret(value: str) -> str:
    """Normalize Docker escaped bcrypt secret used by Naver Commerce API."""
    secret = (value or "").strip().strip('"').strip("'")
    if secret.startswith("$$"):
        secret = secret.replace("$$", "$")
    return secret


def commerce_secret_valid(value: str) -> bool:
    """Naver Commerce client secret is a 29-char bcrypt salt, not Search API secret."""
    secret = normalize_commerce_secret(value)
    return len(secret) == 29 and secret.startswith(("$2a$", "$2b$", "$2y$"))


class SmartStoreUploader:
    def __init__(self, settings: Settings | None = None):
        s = settings or get_settings()
        self._settings = s
        self._client_id = s.naver_client_id.strip()
        self._client_secret = normalize_commerce_secret(s.naver_client_secret)
        self._after_service_phone = (s.naver_after_service_phone or "010-0000-0000").strip()
        self._delivery_code = (s.naver_delivery_company_code or "CJGLS").strip()
        self._access_token = ""
        self._token_exp = 0.0
        self._shipping_id: int | None = None
        self._return_id: int | None = None
        self._addr_fetched = False

    def _ensure_token(self) -> None:
        if time.time() < self._token_exp - 60:
            return
        if not self._client_id:
            raise ValueError("NAVER_CLIENT_ID가 비어 있습니다. 네이버 Commerce API 애플리케이션의 Client ID를 입력하세요.")
        if not commerce_secret_valid(self._client_secret):
            raise ValueError(
                "NAVER_CLIENT_SECRET 형식이 잘못되었습니다. "
                "스마트스토어 Commerce API Client Secret은 29자리 bcrypt salt($2a$/$2b$/$2y$...)여야 합니다. "
                "네이버 검색 API의 Client Secret은 NAVER_SEARCH_CLIENT_SECRET에 별도로 입력하세요."
            )
        import bcrypt
        ts = str(int(time.time() * 1000))
        pw = f"{self._client_id}_{ts}"
        hashed = bcrypt.hashpw(pw.encode(), self._client_secret.encode())
        sign = base64.b64encode(hashed).decode()
        r = httpx.post(
            f"{API}/v1/oauth2/token",
            data={"grant_type": "client_credentials", "client_id": self._client_id,
                  "timestamp": ts, "client_secret_sign": sign, "type": "SELF"},
            timeout=10,
        )
        if r.status_code not in (200, 201):
            raise ValueError(f"네이버 Commerce API 인증 실패 HTTP {r.status_code}")
        data = r.json()
        self._access_token = data["access_token"]
        self._token_exp = time.time() + data.get("expires_in", 3600)

    def _headers(self) -> dict:
        self._ensure_token()
        return {"Authorization": f"Bearer {self._access_token}",
                "Content-Type": "application/json;charset=UTF-8"}

    def _auth_header(self) -> dict:
        self._ensure_token()
        return {"Authorization": f"Bearer {self._access_token}"}

    def _ensure_addresses(self) -> None:
        if self._addr_fetched:
            return
        self._addr_fetched = True
        self._ensure_token()
        for path, attr in [("/v2/seller/shipping-addresses", "_shipping_id"),
                            ("/v2/seller/return-addresses", "_return_id")]:
            try:
                r = httpx.get(f"{API}{path}", headers=self._auth_header(), timeout=10)
                if r.status_code == 200:
                    data = r.json()
                    items = (data if isinstance(data, list)
                             else data.get("shippingAddresses")
                             or data.get("returnAddresses") or [])
                    for item in (items if isinstance(items, list) else []):
                        if item.get("defaultYn") == "Y" or item.get("isDefault"):
                            addr_id = item.get("addressNo") or item.get("id")
                            if addr_id:
                                setattr(self, attr, int(addr_id))
                                break
                    if not getattr(self, attr) and isinstance(items, list) and items:
                        addr_id = items[0].get("addressNo") or items[0].get("id")
                        if addr_id:
                            setattr(self, attr, int(addr_id))
            except Exception as e:
                logger.debug("주소 조회 실패 (생략): %s", e)

    def _upload_image(self, url: str) -> str:
        if url.startswith("https://shop-phinf.pstatic.net"):
            return url
        try:
            r = httpx.get(url, timeout=15, follow_redirects=True)
            r.raise_for_status()
            img_bytes = r.content
            ct = r.headers.get("content-type", "image/jpeg").split(";")[0].strip()
            ext = "jpg" if "jpeg" in ct else ct.split("/")[-1]
        except Exception as e:
            logger.warning("이미지 다운로드 실패 [%s]: %s", url, e)
            return ""

        self._ensure_token()
        try:
            resp = httpx.post(
                f"{API}/v1/product-images/upload",
                headers=self._auth_header(),
                files={"imageFiles": (f"img.{ext}", io.BytesIO(img_bytes), ct)},
                timeout=30,
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                cdn = (data.get("images") or [{}])[0].get("url") or data.get("url", "")
                if cdn:
                    return cdn
            logger.warning("스마트스토어 이미지 업로드 실패 %s: %s", resp.status_code, resp.text[:200])
        except Exception as e:
            logger.warning("스마트스토어 이미지 업로드 예외: %s", e)
        return ""

    def _prepare_images(self, urls: list[str], max_count: int = 5) -> list[str]:
        result = []
        for url in urls[:max_count]:
            if not url:
                continue
            cdn = self._upload_image(url)
            if cdn:
                result.append(cdn)
            time.sleep(0.3)
        return result

    @retry(retry=retry_if_exception_type(httpx.HTTPError),
           stop=stop_after_attempt(2), wait=wait_exponential(min=3, max=15))
    def create_product(self, product: dict) -> dict:
        self._ensure_addresses()
        rep_images = self._prepare_images(product.get("images", [])[:5])
        detail_images = self._prepare_images(product.get("detail_images", [])[:10])
        if not rep_images:
            raise ValueError("스마트스토어: 대표 이미지 CDN 업로드 실패\nIMAGE API 권한이 필요합니다. 네이버 판매자센터 > API 관리 > 권한 신청")
        detail_html = product.get("detail_html", "")
        if detail_images:
            img_block = "\n".join(f'<img src="{u}" style="max-width:860px;display:block;margin:0 auto 4px;">' for u in detail_images)
            detail_html = img_block + ("\n" + detail_html if detail_html else "")
        if not detail_html:
            detail_html = f"<p>{product['name']}</p>"
        cat_raw = product.get("category", "")
        category_id = next((v for k, v in CATEGORY_MAP.items() if k in cat_raw), "50000803")
        origin_raw = product.get("origin", "중국")
        area_code = ORIGIN_CODES.get(origin_raw, "0200037")
        shipping_fee = int(product.get("shipping_fee", 3000))
        fee_type = "FREE" if shipping_fee == 0 else "PAID"
        options_raw = product.get("options", [])
        option_payload = self._build_options(
            options_raw,
            int(product.get("stock", 0) or 0),
            stock_by_variant=product.get("stock_by_variant"),
        )
        brand = product.get("brand") or "수입산"
        payload: dict[str, Any] = {
            "originProduct": {
                "statusType": "SALE", "saleType": "NEW", "leafCategoryId": category_id,
                "name": product["name"][:100],
                "images": {"representativeImage": {"url": rep_images[0]}, "optionalImages": [{"url": u} for u in rep_images[1:]]},
                "detailContent": detail_html,
                "salePrice": (int(product["sell_price"]) // 10) * 10 or 10,
                "stockQuantity": max(0, int(product.get("stock", 0) or 0)),
                "deliveryInfo": {
                    "deliveryType": "DELIVERY", "deliveryAttributeType": "NORMAL", "deliveryCompany": self._delivery_code,
                    "deliveryFee": {"deliveryFeeType": fee_type, **({"baseFee": shipping_fee or 2500, "deliveryFeePayType": "PREPAID"} if fee_type != "FREE" else {})},
                    "claimDeliveryInfo": {
                        "returnDeliveryCompanyPriorityType": "PRIMARY",
                        "returnDeliveryFee": int(product.get("return_fee", 3000)),
                        "exchangeDeliveryFee": int(product.get("return_fee", 3000)),
                        **({"shippingAddressId": self._shipping_id} if self._shipping_id else {}),
                        **({"returnAddressId": self._return_id} if self._return_id else {}),
                    },
                },
                "detailAttribute": {
                    "naverShoppingSearchInfo": {"modelName": product.get("sku", ""), "manufacturerName": brand, "brandName": brand, "catalogMatchingYn": "N"},
                    "afterServiceInfo": {"afterServiceTelephoneNumber": self._after_service_phone, "afterServiceGuideContent": "상품 관련 문의는 고객센터로 연락 주세요."},
                    "originAreaInfo": {"originAreaCode": area_code, "content": origin_raw, "importer": "수입사 미상", "plural": False},
                    "taxType": "TAX", "minorPurchasable": True,
                    "productInfoProvidedNotice": {
                        "productInfoProvidedNoticeType": "ETC",
                        "etc": {
                            "returnCostReason": "상품 이상 시 환불", "noRefundReason": "변심 반품 불가 (상품 특성상)",
                            "qualityAssuranceStandard": "제조사 기준", "compensationProcedure": "고객센터 접수",
                            "troubleShootingContents": "고객센터 문의", "itemName": product["name"][:50],
                            "modelName": product.get("sku", ""), "certificateDetails": "해당없음", "manufacturer": brand,
                            "afterServiceDirector": self._after_service_phone,
                        },
                    },
                    **({"optionInfo": option_payload} if option_payload else {}),
                },
            },
            "smartstoreChannelProduct": {"naverShoppingRegistration": True, "channelProductDisplayStatusType": "ON"},
        }
        r = httpx.post(f"{API}/v2/products", headers=self._headers(), json=payload, timeout=60)
        if r.status_code not in (200, 201):
            raise ValueError(f"SmartStore API {r.status_code}: {r.text[:300]}")
        return r.json()

    @staticmethod
    def _build_options(
        options_raw: list[dict],
        stock: int,
        *,
        stock_by_variant: list[int] | None = None,
    ) -> dict | None:
        if not options_raw:
            return None
        groups: dict[str, Any] = {}
        values_list = [opt.get("values", []) for opt in options_raw[:2]]
        for i, opt in enumerate(options_raw[:2]):
            groups[f"optionGroupName{i+1}"] = opt.get("name", f"옵션{i+1}")
        combinations: list[dict] = []
        expected_count = 0
        if len(values_list) == 1:
            expected_count = len(values_list[0])
        elif len(values_list) == 2:
            expected_count = len(values_list[0]) * len(values_list[1])

        explicit_stock = (
            [max(0, int(value)) for value in stock_by_variant]
            if isinstance(stock_by_variant, list)
            else []
        )
        if explicit_stock and len(explicit_stock) != expected_count:
            raise ValueError(
                "스마트스토어 옵션 재고 수와 옵션 조합 수가 일치하지 않습니다."
            )

        cursor = 0
        if len(values_list) == 1:
            divisor = max(len(values_list[0]), 1)
            for v in values_list[0]:
                clean_v = _clean_option_value(v)
                if clean_v:
                    qty = (
                        explicit_stock[cursor]
                        if explicit_stock
                        else max(0, int(stock) // divisor)
                    )
                    combinations.append({"stockQuantity": qty, "price": 0, "usable": True, "optionName1": clean_v})
                    cursor += 1
        elif len(values_list) == 2:
            divisor = max(len(values_list[0]) * len(values_list[1]), 1)
            for v1 in values_list[0]:
                for v2 in values_list[1]:
                    cv1, cv2 = _clean_option_value(v1), _clean_option_value(v2)
                    if not cv1 or not cv2:
                        continue
                    qty = (
                        explicit_stock[cursor]
                        if explicit_stock
                        else max(0, int(stock) // divisor)
                    )
                    combinations.append({"stockQuantity": qty, "price": 0, "usable": True, "optionName1": cv1, "optionName2": cv2})
                    cursor += 1
        if not combinations:
            return None
        return {"optionCombinationSortType": "CREATE", "optionCombinationGroupNames": groups, "optionCombinations": combinations, "useStockManagement": True}

    @staticmethod
    def _order_datetime(value: str, *, end_of_day: bool = False) -> datetime:
        raw = str(value).strip()
        if len(raw) == 8 and raw.isdigit():
            parsed = datetime.strptime(raw, "%Y%m%d")
            if end_of_day:
                parsed = parsed.replace(hour=23, minute=59, second=59, microsecond=999000)
        else:
            parsed = datetime.fromisoformat(raw)
        kst = timezone(timedelta(hours=9))
        return parsed.astimezone(kst) if parsed.tzinfo else parsed.replace(tzinfo=kst)

    @staticmethod
    def _parse_product_order(row: dict[str, Any]) -> dict[str, Any]:
        content = row.get("content", row)
        order = content["order"]
        product_order = content["productOrder"]
        shipping = product_order.get("shippingAddress") or content.get("shippingAddress") or {}
        order_id = str(order.get("orderId") or "").strip()
        item_id = str(product_order.get("productOrderId") or row.get("productOrderId") or "").strip()
        if not order_id or not item_id:
            raise ValueError("스마트스토어 주문 응답에 주문번호 또는 상품주문번호가 없습니다.")

        quantity = int(next((product_order[key] for key in (
            "remainQuantity", "quantity", "initialQuantity",
        ) if product_order.get(key) is not None), 1))
        listed_price = product_order.get("unitPrice")
        line_total = next((product_order[key] for key in (
            "remainProductAmount", "initialProductAmount", "totalProductAmount",
        ) if product_order.get(key) not in (None, "")), None)
        paid_total = next((product_order[key] for key in (
            "remainPaymentAmount", "initialPaymentAmount", "totalPaymentAmount",
        ) if product_order.get(key) not in (None, "")), 0)
        if line_total is not None:
            unit_price = float(line_total) / max(1, quantity)
        elif listed_price not in (None, ""):
            unit_price = float(listed_price) + float(product_order.get("optionPrice") or 0)
        else:
            unit_price = float(paid_total) / max(1, quantity)

        return {
            "orderId": order_id,
            "productOrderId": item_id,
            "originProductNo": str(product_order.get("originalProductId") or ""),
            "channelProductNo": str(product_order.get("productId") or ""),
            "productName": str(product_order.get("productName") or ""),
            "quantity": quantity,
            "unitPrice": unit_price,
            "buyerName": str(order.get("ordererName") or ""),
            "receiverName": str(shipping.get("name") or ""),
            "receiverAddr": f"{shipping.get('baseAddress') or ''} {shipping.get('detailedAddress') or ''}".strip(),
            "receiverPhone": str(shipping.get("tel1") or shipping.get("tel2") or ""),
            "shippingMessage": str(product_order.get("shippingMemo") or ""),
            "orderedAt": str(order.get("paymentDate") or order.get("orderDate") or ""),
            "status": str(product_order.get("productOrderStatus") or ""),
            "claimStatus": str(product_order.get("claimStatus") or ""),
        }

    @staticmethod
    def _order_response(response: httpx.Response) -> Any:
        if response.status_code != 200:
            raise ValueError(f"스마트스토어 주문 조회 HTTP {response.status_code}")
        payload = response.json()
        if not isinstance(payload, dict) or ("data" not in payload and not payload.get("traceId")):
            raise ValueError("스마트스토어 주문 응답의 형식이 올바르지 않습니다.")
        return payload.get("data")

    def get_orders(
        self,
        from_date: str = "",
        to_date: str = "",
        pay_status: str = "PAYMENT_DONE",
        limit: int | None = 100,
        *,
        raise_on_error: bool = False,
    ) -> list[dict]:
        """Read up to limit orders, or all pages and date windows when limit is None."""
        self._ensure_token()
        try:
            kst = timezone(timedelta(hours=9))
            end = self._order_datetime(to_date, end_of_day=True) if to_date else datetime.now(kst)
            start = self._order_datetime(from_date) if from_date else end - timedelta(days=1)
            if start > end:
                raise ValueError("스마트스토어 주문 조회 시작일이 종료일보다 늦습니다.")
            start = start.replace(microsecond=start.microsecond // 1000 * 1000)
            end = end.replace(microsecond=end.microsecond // 1000 * 1000)
            status = str(pay_status or "").strip().upper()
            params: dict[str, Any] = {
                "rangeType": "PAYED_DATETIME",
                "quantityClaimCompatibility": "true",
            }
            if status in {"PAYMENT_DONE", "PAYED"}:
                params["productOrderStatuses"] = "PAYED"

            remaining = max(1, int(limit)) if limit is not None else None
            orders: dict[str, dict] = {}
            while start <= end:
                window_end = min(end, start + timedelta(days=1))
                page = 1
                page_size = min(remaining, 300) if remaining is not None else 300
                while True:
                    response = httpx.get(
                        f"{API}/v1/pay-order/seller/product-orders",
                        params={
                            **params,
                            "from": start.isoformat(timespec="milliseconds"),
                            "to": window_end.isoformat(timespec="milliseconds"),
                            "page": page,
                            "pageSize": page_size,
                        },
                        headers=self._headers(),
                        timeout=20,
                    )
                    data = self._order_response(response)
                    if data is None:
                        break
                    if not isinstance(data, dict) or not isinstance(data.get("contents"), list):
                        raise ValueError("스마트스토어 주문 목록 응답의 형식이 올바르지 않습니다.")
                    rows = [self._parse_product_order(row) for row in data["contents"]]
                    for order in rows:
                        orders[order["productOrderId"]] = order
                        if remaining is not None and len(orders) >= remaining:
                            return list(orders.values())
                    pagination = data.get("pagination") or {}
                    if not pagination.get("hasNext"):
                        break
                    if not rows or pagination.get("page", page) != page:
                        raise ValueError("스마트스토어 주문 페이지가 진행되지 않았습니다.")
                    page += 1
                if window_end == end:
                    break
                # Both boundaries are inclusive and Naver uses millisecond precision.
                start = window_end + timedelta(milliseconds=1)
            return list(orders.values())
        except Exception as exc:
            if raise_on_error:
                raise
            logger.warning("스마트스토어 주문 수집 실패: %s", type(exc).__name__)
            return []

    def get_product_order(self, product_order_id: str) -> dict[str, Any] | None:
        """Recover one order using Naver's product order number, without changing it."""
        response = httpx.post(
            f"{API}/v1/pay-order/seller/product-orders/query",
            headers=self._headers(),
            json={"productOrderIds": [product_order_id], "quantityClaimCompatibility": True},
            timeout=20,
        )
        data = self._order_response(response)
        if data is None:
            return None
        if not isinstance(data, list):
            raise ValueError("스마트스토어 단건 주문 응답의 형식이 올바르지 않습니다.")
        orders = [self._parse_product_order(row) for row in data]
        return next((row for row in orders if row["productOrderId"] == product_order_id), None)

    def dispatch_product_order(self, product_order_id: str, delivery_company: str, tracking_number: str) -> dict:
        self._ensure_token()
        body = {"dispatchProductOrders": [{"productOrderId": product_order_id, "deliveryMethod": "DELIVERY", "deliveryCompanyCode": delivery_company, "trackingNumber": tracking_number, "dispatchDate": __import__("datetime").datetime.now().astimezone().isoformat(timespec="milliseconds")}]}
        try:
            r = httpx.post(f"{API}/v1/pay-order/seller/product-orders/dispatch", headers=self._headers(), json=body, timeout=20)
            if r.status_code in (200, 201): return {"ok": True, "data": r.json()}
            return {"ok": False, "error": f"HTTP {r.status_code}: {r.text[:200]}"}
        except Exception as exc: return {"ok": False, "error": str(exc)}

    def _search_product_identity(self, product_no: str) -> dict[str, Any]:
        """Resolve a stored SmartStore identifier with exact official search filters.

        The Commerce API supports exact lookup by origin product number
        (PRODUCT_NO) and channel product number (CHANNEL_PRODUCT_NO). This is more
        reliable than scanning generic pages and also tells us when the product is
        truly absent from the current seller catalog.
        """
        self._ensure_token()
        target = str(product_no or "").strip()
        if not target or not target.isdigit():
            return {"found": False, "origin_product_no": "", "channel_product_no": "", "status": ""}

        searches = (
            {
                "searchKeywordType": "PRODUCT_NO",
                "originProductNos": [int(target)],
                "page": 1,
                "size": 100,
                "orderType": "NO",
            },
            {
                "searchKeywordType": "CHANNEL_PRODUCT_NO",
                "channelProductNos": [int(target)],
                "page": 1,
                "size": 100,
                "orderType": "NO",
            },
        )

        for body in searches:
            response = httpx.post(
                f"{API}/v1/products/search",
                headers=self._headers(),
                json=body,
                timeout=30,
            )
            if response.status_code != 200:
                continue
            data = response.json()
            contents = data.get("contents") or []
            if not isinstance(contents, list):
                continue
            for row in contents:
                origin_no = str(row.get("originProductNo") or "").strip()
                channels = row.get("channelProducts") or []
                for channel in channels if isinstance(channels, list) else []:
                    if not isinstance(channel, dict):
                        continue
                    channel_no = str(
                        channel.get("channelProductNo")
                        or channel.get("smartstoreChannelProductNo")
                        or ""
                    ).strip()
                    channel_origin = str(channel.get("originProductNo") or origin_no).strip()
                    aliases = {origin_no, channel_origin, channel_no}
                    aliases.discard("")
                    if target in aliases:
                        return {
                            "found": True,
                            "origin_product_no": channel_origin or origin_no,
                            "channel_product_no": channel_no,
                            "status": str(channel.get("statusType") or row.get("statusType") or ""),
                            "seller_management_code": str(channel.get("sellerManagementCode") or ""),
                        }

                # Some search responses can contain origin rows without a channel.
                if target == origin_no and origin_no:
                    return {
                        "found": True,
                        "origin_product_no": origin_no,
                        "channel_product_no": "",
                        "status": str(row.get("statusType") or ""),
                        "seller_management_code": str(row.get("sellerManagementCode") or ""),
                    }

        return {"found": False, "origin_product_no": "", "channel_product_no": "", "status": ""}

    def resolve_origin_product_no(self, product_no: str, *, max_pages: int = 50) -> str:
        """Resolve either originProductNo or channelProductNo to originProductNo."""
        identity = self._search_product_identity(product_no)
        if identity.get("found"):
            return str(identity.get("origin_product_no") or "").strip()
        return ""

    def _get_origin_product(self, product_no: str) -> tuple[str, dict[str, Any], str]:
        """Return (canonical originProductNo, payload, error)."""
        self._ensure_token()
        requested = str(product_no or "").strip()
        if not requested:
            return "", {}, "스마트스토어 상품번호가 비어 있습니다."

        response = httpx.get(
            f"{API}/v2/products/origin-products/{requested}",
            headers=self._headers(),
            timeout=15,
        )
        canonical = requested

        if response.status_code == 404:
            identity = self._search_product_identity(requested)
            if not identity.get("found"):
                return (
                    requested,
                    {},
                    "스마트스토어 현재 상품목록에 존재하지 않는 상품입니다. "
                    "삭제·판매종료·다른 계정 상품번호 여부를 확인하세요.",
                )
            status = str(identity.get("status") or "").upper()
            canonical = str(identity.get("origin_product_no") or "").strip()
            if status == "DELETE":
                return canonical or requested, {}, "스마트스토어에서 삭제된 상품입니다."
            if canonical:
                response = httpx.get(
                    f"{API}/v2/products/origin-products/{canonical}",
                    headers=self._headers(),
                    timeout=15,
                )

        if response.status_code != 200:
            return (
                canonical or requested,
                {},
                f"상품 조회 실패 HTTP {response.status_code}: {response.text[:200]}",
            )
        return canonical, response.json(), ""

    def update_stock(self, origin_product_no: str, channel_product_no: str, qty: int) -> dict:
        try:
            canonical, payload, error = self._get_origin_product(origin_product_no)
            if error:
                return {"ok": False, "error": error}
            origin = payload.get("originProduct") or payload
            origin["stockQuantity"] = max(0, int(qty))
            r_put = httpx.put(
                f"{API}/v2/products/origin-products/{canonical}",
                headers=self._headers(),
                json=payload,
                timeout=30,
            )
            if r_put.status_code in (200, 201):
                return {"ok": True, "origin_product_no": canonical}
            return {"ok": False, "error": f"HTTP {r_put.status_code}: {r_put.text[:200]}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_current_price(self, origin_product_no: str) -> dict:
        """Return the live sale price and canonical origin-product number."""
        try:
            canonical, payload, error = self._get_origin_product(origin_product_no)
            if error:
                not_found = (
                    "현재 상품목록에 존재하지 않는 상품" in error
                    or "삭제된 상품" in error
                    or "존재하지 않는 상품" in error
                )
                return {"ok": False, "error": error, "not_found": not_found}
            origin = payload.get("originProduct") or payload
            price = int(origin.get("salePrice") or 0)
            if price <= 0:
                return {"ok": False, "error": "스마트스토어 현재 판매가를 찾지 못했습니다."}
            return {"ok": True, "price": price, "origin_product_no": canonical}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def update_price(self, origin_product_no: str, price: int) -> dict:
        """Update an origin product sale price using the canonical current endpoint."""
        try:
            canonical, payload, error = self._get_origin_product(origin_product_no)
            if error:
                return {"ok": False, "error": error}
            origin = payload.get("originProduct") or payload
            origin["salePrice"] = (max(10, int(price)) // 10) * 10 or 10
            r_put = httpx.put(
                f"{API}/v2/products/origin-products/{canonical}",
                headers=self._headers(),
                json=payload,
                timeout=30,
            )
            if r_put.status_code in (200, 201):
                return {
                    "ok": True,
                    "price": origin["salePrice"],
                    "origin_product_no": canonical,
                }
            return {"ok": False, "error": f"HTTP {r_put.status_code}: {r_put.text[:300]}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def update_product_content(self, origin_product_no: str, name: str | None = None, detail_html: str | None = None) -> dict:
        try:
            canonical, payload, error = self._get_origin_product(origin_product_no)
            if error:
                return {"ok": False, "error": error}
            origin = payload.get("originProduct") or payload
            if name:
                origin["name"] = name[:100]
            if detail_html:
                origin["detailContent"] = detail_html
            r_put = httpx.put(
                f"{API}/v2/products/origin-products/{canonical}",
                headers=self._headers(),
                json=payload,
                timeout=30,
            )
            if r_put.status_code in (200, 201):
                return {"ok": True, "origin_product_no": canonical}
            return {"ok": False, "error": f"HTTP {r_put.status_code}: {r_put.text[:200]}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def list_origin_products(self, max_pages: int = 20, page_size: int = 50) -> list[dict]:
        self._ensure_token(); results: list[dict] = []
        for page in range(1, max_pages + 1):
            r = httpx.get(f"{API}/v2/products", headers=self._headers(), params={"page": page, "size": page_size}, timeout=20)
            if r.status_code != 200: raise ValueError(f"스마트스토어 상품목록 조회 실패 HTTP {r.status_code}: {r.text[:300]}")
            data = r.json(); page_items = data.get("contents") or data.get("content") or []
            if not page_items: break
            for item in page_items:
                channel_products = item.get("channelProducts") or []; origin = channel_products[0] if channel_products else item
                results.append({"originProductNo": str(item.get("originProductNo") or origin.get("originProductNo") or ""), "name": origin.get("name") or item.get("name", ""), "salePrice": origin.get("salePrice") or item.get("salePrice", 0)})
            if len(page_items) < page_size: break
        return results


_uploader: SmartStoreUploader | None = None


def get_smartstore_uploader() -> SmartStoreUploader:
    global _uploader
    settings = get_settings()
    if _uploader is None or _uploader._settings is not settings:
        _uploader = SmartStoreUploader(settings)
    return _uploader


def reset_smartstore_uploader() -> None:
    global _uploader
    _uploader = None
