from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.models import OSProduct
from app.os.outbox import (
    claim_outbox_events,
    mark_outbox_succeeded,
    record_state_transition,
    stage_outbox_event,
)
from app.os.saas_models import (
    DEFAULT_TENANT_ID,
    OSMarketplaceAccount,
    OSOutboxEvent,
    OSStateTransitionEvent,
    OSTenant,
)
from app.os.schema import ensure_os_schema
from scripts.upgrade_database_schema import _existing_revision


def test_commerce_os_schema_seeds_default_owner_tenant():
    ensure_os_schema()
    with get_db() as db:
        tenant = db.get(OSTenant, DEFAULT_TENANT_ID)
        assert tenant is not None
        assert tenant.slug == "default"
        assert tenant.status == "active"


def test_existing_single_operator_writes_inherit_default_tenant():
    ensure_os_schema()
    sku = f"TEST-{uuid4().hex}"
    with get_db() as db:
        product = OSProduct(
            sku=sku,
            name="tenant compatibility",
            brand="",
            category="",
            origin="",
            material="",
            status="draft",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.commit()
        db.refresh(product)
        product_id = product.id
        assert product.tenant_id == DEFAULT_TENANT_ID

    with get_db() as db:
        row = db.get(OSProduct, product_id)
        if row:
            db.delete(row)
            db.commit()


def test_marketplace_accounts_are_tenant_scoped():
    ensure_os_schema()
    account_key = f"test-{uuid4().hex}"
    with get_db() as db:
        account = OSMarketplaceAccount(
            tenant_id=DEFAULT_TENANT_ID,
            platform="smartstore",
            account_key=account_key,
            display_name="test",
            status="active",
            credentials_ref="env:TEST",
            capabilities_json="[]",
            metadata_json="{}",
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        account_id = account.id
        assert account.tenant_id == DEFAULT_TENANT_ID

    with get_db() as db:
        row = db.get(OSMarketplaceAccount, account_id)
        if row:
            db.delete(row)
            db.commit()


def test_outbox_is_staged_and_claimed_as_durable_business_event():
    ensure_os_schema()
    event_key = f"test:{uuid4().hex}"

    with get_db() as db:
        event = stage_outbox_event(
            db,
            event_type="marketplace.price.update",
            aggregate_type="listing",
            aggregate_id="123",
            payload={"price": 34900},
            event_key=event_key,
        )
        event_id = event.id
        db.commit()

    with get_db() as db:
        rows = claim_outbox_events(db, limit=20)
        event = next(row for row in rows if row.id == event_id)
        assert event.status == "processing"
        assert event.attempts == 1
        mark_outbox_succeeded(db, event)
        db.commit()

    with get_db() as db:
        row = db.get(OSOutboxEvent, event_id)
        assert row is not None
        assert row.status == "succeeded"
        db.delete(row)
        db.commit()


def test_outbox_rolls_back_with_business_transaction():
    ensure_os_schema()
    event_key = f"rollback:{uuid4().hex}"
    with get_db() as db:
        stage_outbox_event(
            db,
            event_type="supplier.order.create",
            aggregate_type="fulfillment",
            aggregate_id="999",
            payload={"quantity": 1},
            event_key=event_key,
        )
        db.rollback()

    with get_db() as db:
        assert db.query(OSOutboxEvent).filter_by(event_key=event_key).first() is None


def test_state_transition_history_is_append_only_event():
    ensure_os_schema()
    marker = uuid4().hex
    with get_db() as db:
        event = record_state_transition(
            db,
            entity_type="order_item",
            entity_id=marker,
            from_state="VALIDATED",
            to_state="SKU_MATCHED",
            reason="exact SKU mapping",
            actor="test",
            metadata={"source": "pytest"},
        )
        event_id = event.id
        db.commit()

    with get_db() as db:
        row = db.get(OSStateTransitionEvent, event_id)
        assert row is not None
        assert row.entity_id == marker
        assert row.from_state == "VALIDATED"
        assert row.to_state == "SKU_MATCHED"
        db.delete(row)
        db.commit()


def test_schema_upgrade_baseline_detection():
    assert _existing_revision(set()) == "base"
    assert _existing_revision({"os_products"}) == "20260814_0001"
    assert _existing_revision({"os_products", "os_offer_verifications"}) == "20260814_0002"
    assert _existing_revision({"alembic_version", "os_products"}) is None
