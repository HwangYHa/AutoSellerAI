"""Commercial fact verification state for supplier offers.

Unknown is never represented as zero. Commercial values live on OSSupplierOffer;
this record states whether those values are trustworthy enough for pricing,
inventory and supplier-order automation.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, synonym

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OSOfferVerification(Base):
    __tablename__ = "os_offer_verifications"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    offer_id: Mapped[int] = mapped_column(
        ForeignKey("os_supplier_offers.id", ondelete="CASCADE"), unique=True, index=True
    )
    price_known: Mapped[bool] = mapped_column(Boolean, default=False)
    shipping_fee_known: Mapped[bool] = mapped_column(Boolean, default=False)
    stock_known: Mapped[bool] = mapped_column(Boolean, default=False)
    moq_known: Mapped[bool] = mapped_column(Boolean, default=False)

    # Canonical MercantOS names. Legacy Python attributes remain as synonyms so
    # older services continue to work during the expand-contract transition.
    option_id_known: Mapped[bool] = mapped_column(Boolean, default=False)
    authenticity_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    online_sale_allowed: Mapped[bool] = mapped_column(Boolean, default=False)

    verification_status: Mapped[str] = mapped_column(
        String(30), default="unverified", index=True
    )
    verification_source: Mapped[str] = mapped_column(String(80), default="")
    verified_by: Mapped[str] = mapped_column(String(120), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    variant_identity_verified = synonym("option_id_known")
    authenticity_evidence_available = synonym("authenticity_verified")
    note = synonym("notes")

    __table_args__ = (
        CheckConstraint(
            "verification_status IN ('unverified','verified','needs_review','stale','invalidated')",
            name="verification_status_valid",
        ),
    )

    def commercial_facts_complete(self) -> bool:
        return all(
            (
                self.price_known,
                self.shipping_fee_known,
                self.stock_known,
                self.moq_known,
                self.option_id_known,
            )
        )

    def dropship_order_ready(self) -> bool:
        return bool(
            self.verification_status == "verified"
            and self.commercial_facts_complete()
            and self.online_sale_allowed
            and self.authenticity_verified
        )
