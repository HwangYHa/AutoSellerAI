from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.db import get_db
from app.os.models import OSListing, OSProduct, OSProductVariant, OSSalesOrder
from app.os.saas_models import OSTenant
from app.os.schema import ensure_os_schema


def _product(tenant_id: int, sku: str) -> OSProduct:
    return OSProduct(
        tenant_id=int(tenant_id),
        sku=sku,
        name=f"product {sku}",
        brand="",
        category="",
        origin="",
        material="",
        status="active",
        product_type="dropship",
        content_json="{}",
    )


def test_canonical_commerce_identities_are_tenant_scoped():
    ensure_os_schema()
    token = uuid4().hex
    shared_sku = f"SHARED-{token}"
    shared_variant_sku = f"VAR-{token}"
    external_product = f"EXT-P-{token}"
    external_order = f"EXT-O-{token}"

    with get_db() as db:
        tenant = OSTenant(
            slug=f"tenant-{token}",
            name="Tenant identity test",
            status="active",
            plan_code="test",
            settings_json="{}",
        )
        db.add(tenant)
        db.flush()
        tenant2 = int(tenant.id)

        product1 = _product(1, shared_sku)
        product2 = _product(tenant2, shared_sku)
        db.add_all([product1, product2])
        db.flush()

        variant1 = OSProductVariant(
            product_id=int(product1.id),
            sku=shared_variant_sku,
            option_key="default",
            option_json="{}",
            barcode="",
            status="active",
        )
        variant2 = OSProductVariant(
            product_id=int(product2.id),
            sku=shared_variant_sku,
            option_key="default",
            option_json="{}",
            barcode="",
            status="active",
        )
        db.add_all([variant1, variant2])

        listing1 = OSListing(
            tenant_id=1,
            product_id=int(product1.id),
            platform="coupang",
            account_key="default",
            external_product_id=external_product,
            status="active",
            sale_price_krw=10000,
            title="tenant one",
            error="",
        )
        listing2 = OSListing(
            tenant_id=tenant2,
            product_id=int(product2.id),
            platform="coupang",
            account_key="default",
            external_product_id=external_product,
            status="active",
            sale_price_krw=10000,
            title="tenant two",
            error="",
        )
        db.add_all([listing1, listing2])

        order1 = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=external_order,
            status="new",
            buyer_name="",
            receiver_name="",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        order2 = OSSalesOrder(
            tenant_id=tenant2,
            platform="coupang",
            account_key="default",
            external_order_id=external_order,
            status="new",
            buyer_name="",
            receiver_name="",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        db.add_all([order1, order2])
        db.commit()

        ids = {
            "tenant2": tenant2,
            "product1": int(product1.id),
            "product2": int(product2.id),
            "variant1": int(variant1.id),
            "variant2": int(variant2.id),
            "listing1": int(listing1.id),
            "listing2": int(listing2.id),
            "order1": int(order1.id),
            "order2": int(order2.id),
        }

    try:
        with get_db() as db:
            assert db.get(OSProduct, ids["product1"]).sku == shared_sku
            assert db.get(OSProduct, ids["product2"]).sku == shared_sku
            assert db.get(OSListing, ids["listing1"]).external_product_id == external_product
            assert db.get(OSListing, ids["listing2"]).external_product_id == external_product
            assert db.get(OSSalesOrder, ids["order1"]).external_order_id == external_order
            assert db.get(OSSalesOrder, ids["order2"]).external_order_id == external_order

        with pytest.raises(IntegrityError):
            with get_db() as db:
                db.add(_product(1, shared_sku))
                db.commit()
    finally:
        with get_db() as db:
            for model, key in (
                (OSSalesOrder, "order1"),
                (OSSalesOrder, "order2"),
                (OSListing, "listing1"),
                (OSListing, "listing2"),
                (OSProductVariant, "variant1"),
                (OSProductVariant, "variant2"),
                (OSProduct, "product1"),
                (OSProduct, "product2"),
            ):
                row = db.get(model, ids[key])
                if row:
                    db.delete(row)
            tenant = db.get(OSTenant, ids["tenant2"])
            if tenant:
                db.delete(tenant)
            db.commit()
