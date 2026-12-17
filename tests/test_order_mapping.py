from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.models import (
    OSListing,
    OSListingVariant,
    OSProduct,
    OSProductVariant,
    OSSalesOrder,
    OSSalesOrderItem,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.order_mapping import reconcile_order_item_mappings
from app.os.schema import ensure_os_schema


def _delete(db, model, ids):
    for value in ids:
        row = db.get(model, value)
        if row:
            db.delete(row)


def test_exact_external_item_mapping_links_listing_variant_and_active_offer():
    ensure_os_schema()
    token = uuid4().hex
    created: dict[str, list[int]] = {
        "items": [], "orders": [], "listing_variants": [], "listings": [],
        "offers": [], "variants": [], "products": [], "suppliers": [],
    }

    with get_db() as db:
        supplier = OSSupplier(
            code=f"mapping-supplier-{token[:8]}",
            name="Mapping Supplier",
            enabled=True,
            capabilities_json="[]",
        )
        product = OSProduct(
            tenant_id=1,
            sku=f"MAP-{token}",
            name="mapping product",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add_all([supplier, product])
        db.flush()
        variant = OSProductVariant(
            product_id=int(product.id),
            sku=f"MAP-V-{token}",
            option_key="color:black",
            option_json="{}",
            status="active",
        )
        db.add(variant)
        db.flush()
        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            variant_id=int(variant.id),
            supplier_product_id=f"SUP-{token}",
            supplier_variant_id=f"SUP-V-{token}",
            supply_price_krw=10000,
            shipping_fee_krw=3000,
            stock_qty=5,
            moq=1,
            status="active",
            raw_json="{}",
        )
        db.add(offer)
        db.flush()
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key="default",
            external_product_id=f"CP-P-{token}",
            status="active",
            sale_price_krw=22000,
            title="mapping product",
        )
        db.add(listing)
        db.flush()
        listing_variant = OSListingVariant(
            listing_id=int(listing.id),
            variant_id=int(variant.id),
            active_supplier_offer_id=int(offer.id),
            external_item_id=f"CP-I-{token}",
            sale_price_krw=22000,
            status="active",
        )
        db.add(listing_variant)
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"ORDER-{token}",
            status="new",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"CP-I-{token}",
            product_name="mapping product",
            quantity=1,
            unit_sale_price_krw=22000,
            status="exception",
            exception_code="UNLINKED_PRODUCT",
        )
        db.add(item)
        db.commit()

        created["suppliers"].append(int(supplier.id))
        created["products"].append(int(product.id))
        created["variants"].append(int(variant.id))
        created["offers"].append(int(offer.id))
        created["listings"].append(int(listing.id))
        created["listing_variants"].append(int(listing_variant.id))
        created["orders"].append(int(order.id))
        created["items"].append(int(item.id))

    try:
        result = reconcile_order_item_mappings(tenant_id=1, limit=100)
        assert result["mapped"] >= 1

        with get_db() as db:
            item = db.get(OSSalesOrderItem, created["items"][0])
            assert item is not None
            assert item.product_id == created["products"][0]
            assert item.variant_id == created["variants"][0]
            assert item.listing_id == created["listings"][0]
            assert item.listing_variant_id == created["listing_variants"][0]
            assert item.supplier_offer_id == created["offers"][0]
            assert item.exception_code == ""
            assert item.status == "new"
    finally:
        with get_db() as db:
            _delete(db, OSSalesOrderItem, created["items"])
            _delete(db, OSSalesOrder, created["orders"])
            _delete(db, OSListingVariant, created["listing_variants"])
            _delete(db, OSListing, created["listings"])
            _delete(db, OSSupplierOffer, created["offers"])
            _delete(db, OSProductVariant, created["variants"])
            _delete(db, OSProduct, created["products"])
            _delete(db, OSSupplier, created["suppliers"])
            db.commit()


def test_order_mapping_never_guesses_when_external_item_identity_is_ambiguous():
    ensure_os_schema()
    token = uuid4().hex
    product_ids: list[int] = []
    listing_ids: list[int] = []
    variant_ids: list[int] = []
    order_id = item_id = 0

    with get_db() as db:
        for idx in (1, 2):
            product = OSProduct(
                tenant_id=1,
                sku=f"AMB-{idx}-{token}",
                name=f"ambiguous product {idx}",
                status="active",
                product_type="dropship",
                content_json="{}",
            )
            db.add(product)
            db.flush()
            listing = OSListing(
                tenant_id=1,
                product_id=int(product.id),
                platform="smartstore",
                account_key="default",
                external_product_id=f"SS-P-{idx}-{token}",
                status="active",
                sale_price_krw=20000,
                title=product.name,
            )
            db.add(listing)
            db.flush()
            listing_variant = OSListingVariant(
                listing_id=int(listing.id),
                variant_id=None,
                external_item_id=f"DUPLICATE-{token}",
                sale_price_krw=20000,
                status="active",
            )
            db.add(listing_variant)
            db.flush()
            product_ids.append(int(product.id))
            listing_ids.append(int(listing.id))
            variant_ids.append(int(listing_variant.id))

        order = OSSalesOrder(
            tenant_id=1,
            platform="smartstore",
            account_key="default",
            external_order_id=f"SS-ORDER-{token}",
            status="new",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"DUPLICATE-{token}",
            product_name="ambiguous",
            quantity=1,
            unit_sale_price_krw=20000,
            status="new",
        )
        db.add(item)
        db.commit()
        order_id, item_id = int(order.id), int(item.id)

    try:
        result = reconcile_order_item_mappings(tenant_id=1, limit=100)
        assert result["ambiguous"] >= 1
        with get_db() as db:
            item = db.get(OSSalesOrderItem, item_id)
            assert item is not None
            assert item.product_id is None
            assert item.listing_variant_id is None
            assert item.status == "exception"
            assert item.exception_code == "AMBIGUOUS_LISTING_VARIANT"
    finally:
        with get_db() as db:
            _delete(db, OSSalesOrderItem, [item_id])
            _delete(db, OSSalesOrder, [order_id])
            _delete(db, OSListingVariant, variant_ids)
            _delete(db, OSListing, listing_ids)
            _delete(db, OSProduct, product_ids)
            db.commit()
