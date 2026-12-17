"""UTC time helpers for canonical MercantOS data."""
from __future__ import annotations

from datetime import datetime, timezone


UTC = timezone.utc


def utcnow() -> datetime:
    """Return an aware UTC datetime suitable for TIMESTAMPTZ columns."""
    return datetime.now(UTC)


def ensure_utc(value: datetime | None) -> datetime | None:
    """Normalize legacy naive UTC values and aware values to UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
