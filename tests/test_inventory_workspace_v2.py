from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.commerce_automation_models import OSInventoryAutomationState
from app.os.commerce_ops_models import OSInventoryPolicy
from app.os.inventory_ops_service import (
    create_inventory_stock_proposals,
    finalize_inventory_stock_update,
    update_inventory_policies,
)
from app.os.live_ops_read_model import inventory_board
from app.os.models import (
    OSAuditEvent,
    OSListing,
    OSProduct,
    OSSupplier,
    OSSupplierOffer,
)
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


def _seed_product(*, stock: int | None, verified: bool, auto_soldout: bool = True):
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        product = OSProduct(
            tenant_id=1,
            sku=f"INV-{token}",
            name=f"Inventory workspace {token}",
            brand="pytest",
            category="pytest",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        supplier = OSSupplier(
            code=f"ownerclan-inv-{token[:10]}",
            name="OwnerClan inventory test",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        db.add_all([product, supplier])
        db.flush()

        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"SUP-{token}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=12000,
            shipping_fee_krw=3000,
            stock_qty=stock,
            moq=1,
            status="active",
            raw_json="{}",
        )
        listing = OSListing(
            tenant_id=1,
            product_id=int(product.id),
            platform="coupang",
            account_key=f"pytest-{token}",
            external_product_id=f"CP-{token}",
            status="active",
            sale_price_krw=25000,
            title=product.name,
            error="",
        )
        policy = OSInventoryPolicy(
            product_id=int(product.id),
            safety_stock=2,
            reserved_qty=1,
            auto_soldout=auto_soldout,
            sellable=True,
            note="",
        )
        db.add_all([offer, listing, policy])
        db.flush()

        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=True,
            shipping_fee_known=True,
            stock_known=verified,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed=False,
            authenticity_evidence_available=False,
            verification_source="pytest",
            note="",
        )
        db.add(verification)
        db.commit()
        return {
            "token": token,
            "product_id": int(product.id),
            "supplier_id": int(supplier.id),
            "offer_id": int(offer.id),
            "listing_id": int(listing.id),
            "policy_id": int(policy.id),
            "verification_id": int(verification.id),
        }


def _cleanup(ids, extra_supplier_ids=(), extra_offer_ids=()):
    with get_db() as db:
        audits = db.query(OSAuditEvent).filter(
            OSAuditEvent.entity_id.in_([
                str(ids["product_id"]),
                str(ids["listing_id"]),
            ])
        ).all()
        for row in audits:
            db.delete(row)

        state = db.query(OSInventoryAutomationState).filter_by(
            product_id=ids["product_id"]
        ).first()
        if state:
            db.delete(state)

        policy = db.get(OSInventoryPolicy, ids["policy_id"])
        if policy:
            db.delete(policy)

        all_offer_ids = [ids["offer_id"], *extra_offer_ids]
        for offer_id in all_offer_ids:
            verification = db.query(OSOfferVerification).filter_by(
                offer_id=offer_id
            ).first()
            if verification:
                db.delete(verification)
        for offer_id in all_offer_ids:
            offer = db.get(OSSupplierOffer, offer_id)
            if offer:
                db.delete(offer)

        listing = db.get(OSListing, ids["listing_id"])
        if listing:
            db.delete(listing)
        product = db.get(OSProduct, ids["product_id"])
        if product:
            db.delete(product)

        for supplier_id in [ids["supplier_id"], *extra_supplier_ids]:
            supplier = db.get(OSSupplier, supplier_id)
            if supplier:
                db.delete(supplier)
        db.commit()


def test_inventory_board_uses_verified_real_supplier_stock_only():
    ids = _seed_product(stock=8, verified=True)
    extra_supplier_ids = []
    extra_offer_ids = []
    try:
        with get_db() as db:
            unverified_supplier = OSSupplier(
                code=f"onchannel-unverified-{ids['token'][:8]}",
                name="Unverified",
                enabled=True,
                capabilities_json="[]",
                connection_status="ok",
            )
            placeholder_supplier = OSSupplier(
                code=f"coupang_import_{ids['token'][:8]}",
                name="Marketplace import",
                enabled=False,
                capabilities_json="[]",
                connection_status="unknown",
            )
            db.add_all([unverified_supplier, placeholder_supplier])
            db.flush()

            unverified_offer = OSSupplierOffer(
                supplier_id=int(unverified_supplier.id),
                product_id=ids["product_id"],
                supplier_product_id=f"UV-{ids['token']}",
                supplier_variant_id="",
                supply_price_krw=5000,
                shipping_fee_krw=0,
                stock_qty=999,
                moq=1,
                status="active",
                raw_json="{}",
            )
            placeholder_offer = OSSupplierOffer(
                supplier_id=int(placeholder_supplier.id),
                product_id=ids["product_id"],
                supplier_product_id=f"MP-{ids['token']}",
                supplier_variant_id="",
                supply_price_krw=1,
                shipping_fee_krw=0,
                stock_qty=1000,
                moq=1,
                status="active",
                raw_json="{}",
            )
            db.add_all([unverified_offer, placeholder_offer])
            db.flush()
            db.add(OSOfferVerification(
                offer_id=int(unverified_offer.id),
                price_known=False,
                shipping_fee_known=False,
                stock_known=False,
                moq_known=False,
                variant_identity_verified=False,
                verification_source="pytest",
                note="",
            ))
            db.add(OSOfferVerification(
                offer_id=int(placeholder_offer.id),
                price_known=True,
                shipping_fee_known=True,
                stock_known=True,
                moq_known=True,
                variant_identity_verified=True,
                verification_source="pytest",
                note="",
            ))
            db.commit()
            extra_supplier_ids.extend([
                int(unverified_supplier.id),
                int(placeholder_supplier.id),
            ])
            extra_offer_ids.extend([
                int(unverified_offer.id),
                int(placeholder_offer.id),
            ])

        board = inventory_board(
            1,
            keyword=f"INV-{ids['token']}",
            limit=100,
        )
        assert board["count"] == 1
        row = board["items"][0]
        assert row["observed_stock"] == 8
        assert row["stock_verified"] is True
        assert row["stock_status"] == "VERIFIED"
        assert row["verified_stock_offer_count"] == 1
        assert row["real_offer_count"] == 2
        assert board["metrics"]["stock_verified"] == 1
        assert board["policy"]["verified_stock_required"] is True
    finally:
        _cleanup(ids, extra_supplier_ids, extra_offer_ids)


def test_inventory_board_marks_unverified_real_stock_unknown():
    ids = _seed_product(stock=77, verified=False)
    try:
        board = inventory_board(
            1,
            keyword=f"INV-{ids['token']}",
            limit=100,
        )
        assert board["count"] == 1
        row = board["items"][0]
        assert row["observed_stock"] is None
        assert row["stock_verified"] is False
        assert row["stock_status"] == "UNVERIFIED"
        assert row["risk"] == "UNKNOWN"
        assert row["proposal_eligible"] is False
        assert board["metrics"]["stock_unverified"] == 1
    finally:
        _cleanup(ids)


def test_bulk_inventory_policy_update_is_local_and_audited():
    ids = _seed_product(stock=8, verified=True)
    try:
        result = update_inventory_policies(
            tenant_id=1,
            product_ids=[ids["product_id"]],
            actor="owner@example.test",
            safety_stock=5,
            reserved_qty=2,
            auto_soldout=True,
            sellable=True,
            note="pytest bulk policy",
        )
        assert result["ok"] is True
        assert result["updated"] == 1
        assert result["marketplace_mutations_performed"] == 0

        with get_db() as db:
            policy = db.get(OSInventoryPolicy, ids["policy_id"])
            assert policy is not None
            assert policy.safety_stock == 5
            assert policy.reserved_qty == 2
            assert policy.auto_soldout is True
            audit = db.query(OSAuditEvent).filter(
                OSAuditEvent.entity_type == "product",
                OSAuditEvent.entity_id == str(ids["product_id"]),
                OSAuditEvent.action == "inventory.policy.update",
            ).order_by(OSAuditEvent.id.desc()).first()
            assert audit is not None
            assert audit.actor == "owner@example.test"
    finally:
        _cleanup(ids)


def test_soldout_stock_proposal_requires_verified_fresh_stock(monkeypatch):
    ids = _seed_product(stock=0, verified=True)
    calls = []

    def fake_create(**kwargs):
        calls.append(kwargs)
        return {
            "id": 501,
            "approval_id": 601,
            "payload": kwargs["payload"],
            "status": "approval_required",
        }

    monkeypatch.setattr(
        "app.os.inventory_ops_service.create_ai_action_proposal",
        fake_create,
    )

    try:
        result = create_inventory_stock_proposals(
            tenant_id=1,
            product_ids=[ids["product_id"]],
            requested_by="pytest",
        )
        assert result["proposal_count"] == 1
        assert result["marketplace_mutations_performed"] == 0
        assert len(calls) == 1
        call = calls[0]
        assert call["action_type"] == "marketplace.stock.update"
        assert call["status"] == "approval_required"
        assert call["risk_level"] == "high"
        assert call["payload"]["listing_id"] == ids["listing_id"]
        assert call["payload"]["quantity"] == 0
        assert call["payload"]["inventory_action"] == "sold_out"
        assert call["evidence"]["stock_verified"] is True
    finally:
        _cleanup(ids)


def test_inventory_stock_finalization_updates_state_only_after_success():
    ids = _seed_product(stock=0, verified=True)
    try:
        result = finalize_inventory_stock_update(
            tenant_id=1,
            product_id=ids["product_id"],
            listing_id=ids["listing_id"],
            inventory_action="sold_out",
            observed_stock=0,
            actor="worker",
        )
        assert result["ok"] is True
        assert result["updated"] is True
        assert result["auto_sold_out"] is True

        with get_db() as db:
            state = db.query(OSInventoryAutomationState).filter_by(
                product_id=ids["product_id"]
            ).first()
            assert state is not None
            assert state.auto_sold_out is True
            assert state.last_action == "sold_out"
            audit = db.query(OSAuditEvent).filter(
                OSAuditEvent.entity_type == "listing",
                OSAuditEvent.entity_id == str(ids["listing_id"]),
                OSAuditEvent.action == "inventory.marketplace.sold_out.finalized",
            ).first()
            assert audit is not None
    finally:
        _cleanup(ids)
