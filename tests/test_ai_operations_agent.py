from __future__ import annotations

from uuid import uuid4

from app.db import get_db
from app.os.ai_agent import query_operations_agent
from app.os.automation_models import OSAIActionProposal
from app.os.models import OSApprovalRequest, OSListing, OSProduct, OSSupplier, OSSupplierOffer
from app.os.quality_models import OSOfferVerification
from app.os.schema import ensure_os_schema


def _seed_negative_margin_listing():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        supplier = OSSupplier(
            code=f"pytest-{token}",
            name="pytest supplier",
            enabled=True,
            capabilities_json="[]",
            connection_status="ok",
        )
        db.add(supplier)
        db.flush()

        product = OSProduct(
            tenant_id=1,
            sku=f"AGENT-{token}",
            name="Agent negative margin product",
            brand="",
            category="",
            origin="",
            material="",
            status="active",
            product_type="dropship",
            content_json="{}",
        )
        db.add(product)
        db.flush()

        offer = OSSupplierOffer(
            supplier_id=int(supplier.id),
            product_id=int(product.id),
            supplier_product_id=f"SUP-{token}",
            supplier_variant_id="",
            source_url="",
            supply_price_krw=12000,
            shipping_fee_krw=3000,
            stock_qty=10,
            moq=1,
            lead_time_days=0,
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
            sale_price_krw=10000,
            title="Agent negative margin product",
            error="",
        )
        db.add_all([offer, listing])
        db.flush()
        verification = OSOfferVerification(
            offer_id=int(offer.id),
            price_known=True,
            shipping_fee_known=True,
            stock_known=True,
            moq_known=True,
            variant_identity_verified=True,
            online_sale_allowed=False,
            authenticity_evidence_available=False,
            verification_source="pytest",
            note="",
        )
        db.add(verification)
        db.commit()
        return (
            int(supplier.id),
            int(product.id),
            int(offer.id),
            int(listing.id),
            int(verification.id),
        )


def _cleanup(seed_ids, proposal_ids=()):
    supplier_id, product_id, offer_id, listing_id, verification_id = seed_ids
    with get_db() as db:
        for proposal_id in proposal_ids:
            approvals = db.query(OSApprovalRequest).filter(
                OSApprovalRequest.entity_type == "ai_proposal",
                OSApprovalRequest.entity_id == str(int(proposal_id)),
            ).all()
            for approval in approvals:
                db.delete(approval)
            row = db.get(OSAIActionProposal, int(proposal_id))
            if row:
                db.delete(row)
        verification = db.get(OSOfferVerification, verification_id)
        if verification:
            db.delete(verification)
        listing = db.get(OSListing, listing_id)
        if listing:
            db.delete(listing)
        offer = db.get(OSSupplierOffer, offer_id)
        if offer:
            db.delete(offer)
        product = db.get(OSProduct, product_id)
        if product:
            db.delete(product)
        supplier = db.get(OSSupplier, supplier_id)
        if supplier:
            db.delete(supplier)
        db.commit()


def test_agent_answers_negative_margin_from_canonical_records():
    seed = _seed_negative_margin_listing()
    try:
        result = query_operations_agent(
            tenant_id=1,
            query="역마진 상품 보여줘",
            limit=10,
        )
        assert result["ok"] is True
        assert result["intent"] == "negative_margin"
        assert result["rows"]
        row = next(x for x in result["rows"] if x["listing_id"] == seed[3])
        assert row["risk"] == "NEGATIVE"
        assert row["current_price_krw"] == 10000
        assert result["proposals"] == []
        assert result["requires_approval"] is False
    finally:
        _cleanup(seed)


def test_agent_price_request_creates_proposal_without_external_mutation():
    seed = _seed_negative_margin_listing()
    proposal_ids: list[int] = []
    try:
        result = query_operations_agent(
            tenant_id=1,
            query="역마진 상품 가격 변경안 만들어줘",
            limit=10,
        )
        assert result["ok"] is True
        assert result["intent"] == "price_proposal"
        assert result["requires_approval"] is True
        assert result["proposals"]

        proposal = next(
            x for x in result["proposals"]
            if int(x["payload"]["listing_id"]) == seed[3]
        )
        proposal_ids.append(int(proposal["id"]))
        assert proposal["status"] == "approval_required"
        assert proposal["action_type"] == "marketplace.price.update"
        assert int(proposal["payload"]["price_krw"]) > 10000

        second = query_operations_agent(
            tenant_id=1,
            query="역마진 상품 가격 변경안 만들어줘",
            limit=10,
        )
        repeated = next(
            x for x in second["proposals"]
            if int(x["payload"]["listing_id"]) == seed[3]
        )
        assert int(repeated["id"]) == int(proposal["id"])
    finally:
        _cleanup(seed, proposal_ids)


def test_agent_can_answer_engineering_progress():
    result = query_operations_agent(
        tenant_id=1,
        query="개발 진행률과 남은 작업 알려줘",
        limit=5,
    )
    assert result["intent"] == "roadmap"
    assert "가중 개발 진행률은 100.0%" in result["answer"]
    assert "다음 우선 작업은 없음" in result["answer"]
    assert result["rows"] == []
