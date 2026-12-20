from __future__ import annotations

from types import SimpleNamespace
import pytest

from app.os.catalog import _resolve_product


class ConflictSession:
    def query(self, *args): return self
    def filter(self, *args): return self
    def first(self): return (42,)


def test_explicit_supplier_ingest_rejects_cross_product_identity_steal():
    with pytest.raises(ValueError, match="SUPPLIER_IDENTITY_ALREADY_LINKED_TO_ANOTHER_PRODUCT"):
        _resolve_product(
            ConflictSession(),
            SimpleNamespace(id=7),
            SimpleNamespace(supplier_product_id="SOURCE-123"),
            99,
        )
