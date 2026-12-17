from __future__ import annotations

from sqlalchemy.dialects import postgresql

from app.db import Base, UTCDateTime
from app.os.models import OSSettlementLine
from app.os.quality_models import OSOfferVerification
from app.os.settlement_backbone import calculate_net_profit_krw
from app.os.state import (
    FULFILLMENT_STATES,
    OFFER_VERIFICATION_STATES,
    SETTLEMENT_STAGES,
)


def test_constraint_naming_convention_is_deterministic():
    convention = Base.metadata.naming_convention
    assert convention["pk"] == "pk_%(table_name)s"
    assert convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    assert convention["uq"] == "uq_%(table_name)s_%(column_0_N_name)s"
    assert convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"


def test_utc_datetime_compiles_to_postgresql_timestamptz():
    compiled = str(UTCDateTime().compile(dialect=postgresql.dialect())).upper()
    assert "TIME ZONE" in compiled


def test_offer_verification_fails_closed_until_policy_and_authenticity_are_verified():
    row = OSOfferVerification(
        offer_id=1,
        price_known=True,
        shipping_fee_known=True,
        stock_known=True,
        moq_known=True,
        option_id_known=True,
        variant_identity_verified=True,
        online_sale_allowed=False,
        authenticity_evidence_available=True,
        authenticity_verified=True,
        verification_status="verified",
        verification_source="pytest",
        verified_by="pytest",
        note="",
    )
    assert row.known_facts_complete() is True
    assert row.dropship_order_ready() is False

    row.online_sale_allowed = True
    assert row.dropship_order_ready() is True

    row.verification_status = "stale"
    assert row.dropship_order_ready() is False


def test_requested_state_machines_are_explicit():
    assert OFFER_VERIFICATION_STATES.can("unverified", "needs_review")
    assert OFFER_VERIFICATION_STATES.can("verified", "stale")
    assert not OFFER_VERIFICATION_STATES.can("invalidated", "verified")

    assert FULFILLMENT_STATES.can("failed", "pending_approval")
    assert FULFILLMENT_STATES.can("failed", "approved")
    assert FULFILLMENT_STATES.can("failed", "cancelled")

    assert SETTLEMENT_STAGES.can("estimated", "confirmed")
    assert not SETTLEMENT_STAGES.can("confirmed", "estimated")


def test_settlement_profit_uses_integer_krw_and_other_cost():
    line = OSSettlementLine(
        tenant_id=1,
        order_item_id=1,
        platform="coupang",
        settlement_stage="estimated",
        gross_revenue_krw=100_000,
        supply_cost_krw=55_000,
        platform_fee_krw=10_000,
        shipping_cost_krw=3_000,
        ad_cost_krw=5_000,
        ad_cost_attribution_status="attributed",
        return_cost_krw=1_000,
        tax_cost_krw=2_000,
        other_cost_krw=4_000,
        net_profit_krw=20_000,
        is_finalized=False,
        status="estimated",
    )
    assert calculate_net_profit_krw(line) == 20_000
    assert isinstance(calculate_net_profit_krw(line), int)


def test_backbone_columns_exist_in_canonical_metadata():
    expected = {
        "fulfillment_id",
        "settlement_stage",
        "ad_cost_attribution_status",
        "other_cost_krw",
        "is_finalized",
        "finalized_at",
    }
    assert expected <= set(OSSettlementLine.__table__.columns.keys())

    check_names = {c.name for c in OSSettlementLine.__table__.constraints if c.name}
    assert "ck_os_settlement_lines_settlement_net_profit_formula" in check_names
