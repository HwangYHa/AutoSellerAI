"""판매채널에 이미 등록된 상품을 로컬 DB로 역동기화한다.

AutoSellerAI를 통하지 않고 쿠팡 Wing 또는 네이버 스마트스토어 판매자센터에서
직접 등록/수정한 상품도 내부 상품관리·SEO 기능에서 사용할 수 있도록 읽어 온다.
플랫폼에는 쓰기 작업을 하지 않는다.

동기화 원칙
1. 동일 platform/platform_id Listing이 있으면 외부 상품명·판매가·이미지 등 변경사항을 갱신한다.
2. Listing은 없지만 IMPORT-{platform}-{platform_id} 상품이 있으면 다시 연결한다.
3. 이름이 같은 로컬 상품이 있고 해당 플랫폼 Listing이 없으면 그 상품에 연결한다.
4. 나머지는 source={platform}_import 신규 Product로 만든다.
5. 판매채널 API의 상대 이미지 경로는 DB에 저장하기 전에 브라우저 표시 가능한 절대 URL로 정규화한다.
6. SQLite 쓰기 트랜잭션은 상품 1건 단위로 짧게 유지하고 lock 충돌 시 해당 상품만 재시도한다.
"""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import httpx
from sqlalchemy.exc import OperationalError

from app.db import Listing, Product, get_db
from app.media.marketplace_images import (
    extract_coupang_product_images,
    normalize_image_list,
    normalize_image_url,
)
from app.seo.duplicate_detector import _normalize

logger = logging.getLogger(__name__)

_SYNC_LOCK_RETRIES = 6
_SYNC_LOCK_BACKOFF_SECONDS = 0.25


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _is_database_locked(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "database is locked" in text or "database table is locked" in text


def _item_images(item: dict, platform: str) -> tuple[list[str], list[str]]:
    """신/구 카탈로그 아이템 포맷을 모두 지원한다."""
    images = item.get("images")
    if not isinstance(images, list):
        image = item.get("image")
        images = [image] if image else []
    details = item.get("detail_images")
    if not isinstance(details, list):
        details = []
    return (
        normalize_image_list(images, platform=platform),
        normalize_image_list(details, platform=platform),
    )


def _find_or_link_product(
    db,
    platform: str,
    platform_id: str,
    item: dict,
) -> tuple[Product, bool]:
    """Returns (product, created).

    Supplier-origin products are linked by the SKU embedded in marketplace metadata
    before any name-based fallback. This preserves wholesale lineage after reverse sync.
    """
    name = str(item.get("name", "") or "").strip()
    price = _number(item.get("price"))
    sku = f"IMPORT-{platform}-{platform_id}"[:120]

    existing = db.query(Product).filter_by(sku=sku).first()
    if existing:
        return existing, False

    seller_sku = str(item.get("seller_sku") or "").strip()
    if seller_sku:
        supplier_product = db.query(Product).filter_by(sku=seller_sku).first()
        if supplier_product is not None:
            return supplier_product, False

    target_key = _normalize(name)[:30]
    if target_key:
        for candidate in db.query(Product).all():
            if _normalize(candidate.name)[:30] != target_key:
                continue
            already_linked = db.query(Listing).filter_by(
                product_id=candidate.id, platform=platform, status="success"
            ).first()
            if not already_linked:
                return candidate, False

    images, detail_images = _item_images(item, platform)
    product = Product(
        sku=sku,
        source=f"{platform}_import",
        source_id=platform_id,
        name=name[:300],
        supply_price=0.0,
        sell_price=price,
        category=str(item.get("category", "") or "")[:200],
        brand=str(item.get("brand", "") or "")[:120],
        images=json.dumps(images, ensure_ascii=False),
        detail_images=json.dumps(detail_images, ensure_ascii=False),
        status="listed",
    )
    db.add(product)
    db.flush()
    return product, True


def _apply_external_fields(product: Product, item: dict, platform: str) -> bool:
    """판매자센터에서 바뀐 사용자 노출 필드를 로컬 Product에 반영한다."""
    changed = False

    name = str(item.get("name", "") or "").strip()
    if name and product.name != name[:300]:
        product.name = name[:300]
        changed = True

    price = _number(item.get("price"))
    if price > 0 and abs(float(product.sell_price or 0) - price) > 0.01:
        product.sell_price = price
        changed = True

    category = str(item.get("category", "") or "").strip()
    if category and product.category != category[:200]:
        product.category = category[:200]
        changed = True

    brand = str(item.get("brand", "") or "").strip()
    if brand and product.brand != brand[:120]:
        product.brand = brand[:120]
        changed = True

    images, details = _item_images(item, platform)
    if images:
        images_json = json.dumps(images, ensure_ascii=False)
        if product.images != images_json:
            product.images = images_json
            changed = True
    if details:
        details_json = json.dumps(details, ensure_ascii=False)
        if product.detail_images != details_json:
            product.detail_images = details_json
            changed = True

    if product.status != "listed":
        product.status = "listed"
        changed = True

    return changed


def _sync_marketplace_identities(db, *, platform: str, listing: Listing, item: dict) -> None:
    """Persist channel identifiers while catalog detail is already in memory."""
    from app.services.data_graph import _upsert_identity

    pairs: list[tuple[str, str]] = []
    platform_id = str(item.get("platform_id") or "").strip()
    if platform == "coupang":
        if platform_id:
            pairs.append(("seller_product_id", platform_id))
        for value in item.get("vendor_item_ids") or []:
            value = str(value or "").strip()
            if value:
                pairs.append(("vendor_item_id", value))
        for value in item.get("seller_product_item_ids") or []:
            value = str(value or "").strip()
            if value:
                pairs.append(("seller_product_item_id", value))
    elif platform == "smartstore":
        if platform_id:
            pairs.append(("origin_product_no", platform_id))
        channel_product_no = str(item.get("channel_product_no") or "").strip()
        if channel_product_no:
            pairs.append(("channel_product_no", channel_product_no))

    seen: set[tuple[str, str]] = set()
    for identity_type, identity_value in pairs:
        key = (identity_type, identity_value)
        if key in seen:
            continue
        seen.add(key)
        _upsert_identity(
            db,
            product_id=int(listing.product_id),
            listing_id=int(listing.id),
            platform=platform,
            identity_type=identity_type,
            identity_value=identity_value,
        )

def _sync_one(platform: str, item: dict) -> str:
    """한 상품만 짧은 트랜잭션으로 반영하고 결과 종류를 반환한다."""
    platform_id = str(item.get("platform_id", "") or "").strip()
    name = str(item.get("name", "") or "").strip()
    if not platform_id or not name:
        return "skipped"

    with get_db() as db:
        listing = db.query(Listing).filter_by(
            platform=platform, platform_id=platform_id
        ).first()

        if listing:
            product = db.query(Product).filter_by(id=listing.product_id).first()
            changed = False

            # Repair an already-created marketplace-import Product when the channel
            # exposes the original AutoSellerAI SKU. This is intentionally exact-SKU
            # only; name similarity is never allowed to rewrite lineage automatically.
            seller_sku = str(item.get("seller_sku") or "").strip()
            if seller_sku:
                canonical = db.query(Product).filter_by(sku=seller_sku).first()
                if canonical is not None and canonical.id != listing.product_id:
                    old_product = product
                    listing.product_id = canonical.id
                    product = canonical
                    changed = True
                    if (
                        old_product is not None
                        and str(old_product.source or "").endswith("_import")
                        and not db.query(Listing).filter(
                            Listing.product_id == old_product.id,
                            Listing.id != listing.id,
                        ).first()
                    ):
                        old_product.status = "orphaned_import"

            if product:
                changed = _apply_external_fields(product, item, platform) or changed
            if listing.status != "success" or listing.error:
                listing.status = "success"
                listing.error = ""
                changed = True
            _sync_marketplace_identities(db, platform=platform, listing=listing, item=item)
            db.commit()
            return "updated" if changed else "skipped"

        product, was_created = _find_or_link_product(db, platform, platform_id, item)
        _apply_external_fields(product, item, platform)
        listing = Listing(
            product_id=product.id,
            platform=platform,
            platform_id=platform_id,
            status="success",
        )
        db.add(listing)
        db.flush()
        _sync_marketplace_identities(db, platform=platform, listing=listing, item=item)
        db.commit()
        return "created" if was_created else "linked"


def _sync(platform: str, items: list[dict]) -> dict:
    from app.services.data_graph import ensure_data_graph_schema

    ensure_data_graph_schema()
    counts = {"created": 0, "linked": 0, "updated": 0, "skipped": 0}
    failed = 0
    errors: list[str] = []

    for item in items:
        platform_id = str(item.get("platform_id", "") or "").strip()
        for attempt in range(_SYNC_LOCK_RETRIES + 1):
            try:
                outcome = _sync_one(platform, item)
                counts[outcome] += 1
                break
            except OperationalError as exc:
                if not _is_database_locked(exc):
                    raise
                if attempt >= _SYNC_LOCK_RETRIES:
                    failed += 1
                    msg = f"{platform_id or '?'}: SQLite lock 재시도 초과"
                    errors.append(msg)
                    logger.error("카탈로그 동기화 %s", msg)
                    break
                delay = min(2.0, _SYNC_LOCK_BACKOFF_SECONDS * (2 ** attempt))
                logger.warning(
                    "카탈로그 동기화 SQLite lock [%s/%s] 상품=%s, %.2fs 후 재시도",
                    attempt + 1,
                    _SYNC_LOCK_RETRIES,
                    platform_id or "?",
                    delay,
                )
                time.sleep(delay)
            except Exception as exc:
                failed += 1
                msg = f"{platform_id or '?'}: {exc}"
                errors.append(msg[:500])
                logger.exception("카탈로그 상품 동기화 실패 [%s/%s]", platform, platform_id)
                break

    result = {
        "ok": failed == 0,
        "total_found": len(items),
        **counts,
        "failed": failed,
    }
    if errors:
        result["error"] = "; ".join(errors[:5])
        result["errors"] = errors[:50]
    return result


def _coupang_item(summary: dict, detail: dict) -> dict:
    detail_items = detail.get("items") or []
    prices = [
        _number(x.get("salePrice"))
        for x in detail_items
        if _number(x.get("salePrice")) > 0
    ]
    images, detail_images = extract_coupang_product_images(detail)
    seller_id = str(summary.get("sellerProductId", "") or detail.get("sellerProductId") or "").strip()
    seller_skus = {
        str(x.get("externalVendorSkuCode") or "").strip()
        for x in detail_items
        if str(x.get("externalVendorSkuCode") or "").strip()
    }
    seller_sku = next(iter(seller_skus)) if len(seller_skus) == 1 else ""
    if len(seller_skus) > 1:
        bases = {
            re.sub(r"-\d+$", "", value)
            for value in seller_skus
            if re.search(r"-\d+$", value)
        }
        if len(bases) == 1 and all(value.startswith(next(iter(bases)) + "-") for value in seller_skus):
            seller_sku = next(iter(bases))
    return {
        "platform_id": seller_id,
        "seller_sku": seller_sku,
        "vendor_item_ids": [
            str(x.get("vendorItemId") or "").strip()
            for x in detail_items
            if str(x.get("vendorItemId") or "").strip()
        ],
        "seller_product_item_ids": [
            str(x.get("sellerProductItemId") or "").strip()
            for x in detail_items
            if str(x.get("sellerProductItemId") or "").strip()
        ],
        "name": (
            detail.get("displayProductName")
            or detail.get("sellerProductName")
            or summary.get("sellerProductName")
            or ""
        ),
        "price": min(prices) if prices else 0.0,
        "category": str(detail.get("displayCategoryCode") or summary.get("displayCategoryCode") or ""),
        "brand": detail.get("brand") or summary.get("brand") or "",
        "images": images,
        "detail_images": detail_images,
        "image": images[0] if images else "",  # 레거시 호환
        "status": detail.get("statusName") or summary.get("statusName") or "",
    }


def _coupang_catalog_items() -> list[dict]:
    """쿠팡 목록 API + 상세 API로 상품명/가격/대표·상세 이미지를 읽는다."""
    from app.platforms.coupang import get_coupang_uploader

    uploader = get_coupang_uploader()
    summaries = uploader.list_seller_products(max_pages=20, page_size=100)
    results: list[dict] = []

    for summary in summaries:
        seller_id = str(summary.get("sellerProductId", "") or "").strip()
        if not seller_id:
            continue
        detail: dict = {}
        try:
            detail = uploader.get_seller_product(seller_id) or {}
        except Exception as exc:
            logger.warning("쿠팡 상품 상세 조회 실패 [%s]: %s", seller_id, exc)
        results.append(_coupang_item(summary, detail))
    return results


def sync_coupang_catalog(max_pages: int = 20) -> dict:
    """쿠팡 Wing 전체 판매상품을 읽어 신규/수정 내용을 로컬 DB에 반영한다."""
    from app.platforms.coupang import get_coupang_uploader

    try:
        uploader = get_coupang_uploader()
        summaries = uploader.list_seller_products(max_pages=max_pages, page_size=100)
        items: list[dict] = []
        for summary in summaries:
            seller_id = str(summary.get("sellerProductId", "") or "").strip()
            if not seller_id:
                continue
            detail: dict = {}
            try:
                detail = uploader.get_seller_product(seller_id) or {}
            except Exception as exc:
                logger.warning("쿠팡 상품 상세 조회 실패 [%s]: %s", seller_id, exc)
            items.append(_coupang_item(summary, detail))
    except Exception as exc:
        logger.error("쿠팡 카탈로그 동기화 실패: %s", exc)
        return {"ok": False, "error": str(exc)}

    return _sync("coupang", items)


def _smartstore_search_page(uploader, page: int, page_size: int) -> dict:
    """네이버 공식 상품 목록 조회 API POST /v1/products/search 호출."""
    payload = {
        "page": page,
        "size": min(max(int(page_size), 1), 500),
        "orderType": "MOD_DATE",
    }
    response = httpx.post(
        "https://api.commerce.naver.com/external/v1/products/search",
        headers=uploader._headers(),
        json=payload,
        timeout=30,
    )
    if response.status_code != 200:
        raise ValueError(
            f"스마트스토어 상품목록 조회 실패 HTTP {response.status_code}: "
            f"{response.text[:500]}"
        )
    return response.json()


def _smartstore_lineage_sku_from_detail(uploader, origin_no: str) -> str:
    """Read the modelName we write as AutoSellerAI SKU, only when lineage recovery needs it."""
    if not origin_no:
        return ""
    try:
        response = httpx.get(
            f"https://api.commerce.naver.com/external/v2/products/origin-products/{origin_no}",
            headers=uploader._headers(),
            timeout=15,
        )
        if response.status_code == 404:
            response = httpx.get(
                f"https://api.commerce.naver.com/external/v2/products/{origin_no}",
                headers=uploader._headers(),
                timeout=15,
            )
        if response.status_code != 200:
            return ""
        data = response.json()
        origin = data.get("originProduct") or data
        return str(
            (origin.get("detailAttribute") or {})
            .get("naverShoppingSearchInfo", {})
            .get("modelName")
            or ""
        ).strip()
    except Exception as exc:
        logger.debug("스마트스토어 공급사 계보 SKU 상세조회 실패 [%s]: %s", origin_no, exc)
        return ""


def _needs_market_lineage_recovery(platform: str, platform_id: str) -> bool:
    with get_db() as db:
        listing = db.query(Listing).filter_by(platform=platform, platform_id=platform_id).first()
        if listing is None:
            return True
        product = db.get(Product, listing.product_id)
        if product is None:
            return True
        return str(product.source or "").endswith("_import") or float(product.supply_price or 0) <= 0


def sync_smartstore_catalog(max_pages: int = 20) -> dict:
    """스마트스토어 판매자센터 전체 상품을 공식 상품검색 API로 역동기화한다."""
    from app.platforms.smartstore import get_smartstore_uploader

    try:
        uploader = get_smartstore_uploader()
        items: list[dict] = []

        for page in range(1, max_pages + 1):
            data = _smartstore_search_page(uploader, page=page, page_size=500)
            contents = data.get("contents") or []
            if not isinstance(contents, list) or not contents:
                break

            for row in contents:
                origin_no = str(row.get("originProductNo") or "").strip()
                channels = row.get("channelProducts") or []
                channel = next(
                    (x for x in channels if x.get("channelServiceType") == "STOREFARM"),
                    channels[0] if channels else {},
                )
                if not origin_no:
                    origin_no = str(channel.get("originProductNo") or "").strip()

                image_obj = channel.get("representativeImage") or {}
                image_url = normalize_image_url(image_obj.get("url"), platform="smartstore")
                seller_sku = str(
                    channel.get("sellerManagementCode")
                    or row.get("sellerManagementCode")
                    or channel.get("modelName")
                    or row.get("modelName")
                    or (
                        (row.get("originProduct") or {})
                        .get("detailAttribute", {})
                        .get("naverShoppingSearchInfo", {})
                        .get("modelName")
                    )
                    or (
                        (channel.get("detailAttribute") or {})
                        .get("naverShoppingSearchInfo", {})
                        .get("modelName")
                    )
                    or ""
                ).strip()
                if not seller_sku and _needs_market_lineage_recovery("smartstore", origin_no):
                    seller_sku = _smartstore_lineage_sku_from_detail(uploader, origin_no)

                items.append({
                    "platform_id": origin_no,
                    "seller_sku": seller_sku,
                    "name": channel.get("name") or row.get("name") or "",
                    "price": channel.get("salePrice") or row.get("salePrice") or 0,
                    "category": channel.get("wholeCategoryName") or channel.get("categoryId") or "",
                    "brand": channel.get("brandName") or "",
                    "images": [image_url] if image_url else [],
                    "image": image_url,
                    "stock": channel.get("stockQuantity") or 0,
                    "status": channel.get("statusType") or "",
                    "modified_at": channel.get("modifiedDate") or "",
                    "channel_product_no": str(channel.get("channelProductNo") or ""),
                })

            total_pages = int(data.get("totalPages") or 0)
            if data.get("last") is True or (total_pages and page >= total_pages):
                break
            if len(contents) < 500 and not total_pages:
                break

    except Exception as exc:
        logger.error("스마트스토어 카탈로그 동기화 실패: %s", exc)
        return {"ok": False, "error": str(exc)}

    return _sync("smartstore", items)
