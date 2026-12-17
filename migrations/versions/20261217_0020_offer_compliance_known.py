"""Distinguish unknown from confirmed-false compliance facts

Revision ID: 20261217_0020_offer_compliance_known
Revises: 20261217_0019_ad_cost_observations
Create Date: 2026-12-17
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261217_0020_offer_compliance_known"
down_revision: Union[str, None] = "20261217_0019_ad_cost_observations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("os_offer_verifications") as batch:
        batch.add_column(
            sa.Column(
                "online_sale_allowed_known",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch.add_column(
            sa.Column(
                "authenticity_evidence_known",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    # Previous verified rows could only have reached verified when both values
    # were true. Historical false remains UNKNOWN for safety.
    op.execute(
        """
        UPDATE os_offer_verifications
        SET online_sale_allowed_known = TRUE
        WHERE online_sale_allowed IS TRUE OR verification_status = 'verified'
        """
    )
    op.execute(
        """
        UPDATE os_offer_verifications
        SET authenticity_evidence_known = TRUE
        WHERE authenticity_evidence_available IS TRUE OR verification_status = 'verified'
        """
    )

    # Any row that no longer satisfies the explicit-known contract must leave
    # verified state until an operator/API evidence source confirms the facts.
    op.execute(
        """
        UPDATE os_offer_verifications
        SET verification_status = 'needs_review'
        WHERE verification_status = 'verified'
          AND (
              online_sale_allowed_known IS NOT TRUE
              OR authenticity_evidence_known IS NOT TRUE
              OR online_sale_allowed IS NOT TRUE
              OR authenticity_evidence_available IS NOT TRUE
          )
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("os_offer_verifications") as batch:
        batch.drop_column("authenticity_evidence_known")
        batch.drop_column("online_sale_allowed_known")
