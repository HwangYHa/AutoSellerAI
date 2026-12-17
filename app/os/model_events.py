"""ORM invariants that cannot be left to individual callers."""
from __future__ import annotations

from sqlalchemy import event

from app.os.models import OSListing, OSSalesOrderItem


@event.listens_for(OSListing, "before_insert")
def _ensure_pending_listing_identity(mapper, connection, target: OSListing) -> None:  # noqa: ARG001
    """Avoid duplicate empty external IDs before a marketplace ID exists.

    A listing is unique by internal product/platform/account before publication.
    The marketplace external ID only exists after publication.  Using one shared
    empty string would violate the external-ID unique constraint as soon as two
    draft listings exist on the same platform.  A deterministic internal pending
    identity keeps the row valid until the real external ID replaces it.
    """
    if not str(target.external_product_id or "").strip():
        target.external_product_id = f"__pending__:{target.product_id}"



@event.listens_for(OSSalesOrderItem, "before_insert")
@event.listens_for(OSSalesOrderItem, "before_update")
def _maintain_order_item_line_gross(mapper, connection, target: OSSalesOrderItem) -> None:  # noqa: ARG001
    """Keep item gross amount deterministic in integer KRW."""
    quantity = int(target.quantity or 0)
    unit_price = int(target.unit_sale_price_krw or 0)
    if quantity <= 0:
        return
    target.line_gross_krw = quantity * unit_price
