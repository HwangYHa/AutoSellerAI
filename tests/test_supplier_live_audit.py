from __future__ import annotations

import inspect

from app.os.supplier_live_audit import supplier_live_data_audit, supplier_remote_sample


def test_supplier_audit_is_read_only_by_contract():
    source = inspect.getsource(supplier_live_data_audit)
    for forbidden in ("db.add(", "db.commit(", "ensure_os_schema(", "ingest_supplier_catalog_item("):
        assert forbidden not in source


def test_remote_probe_is_opt_in():
    source = inspect.getsource(supplier_live_data_audit)
    assert "supplier_remote_sample(" not in source
    assert "adapter.get_product(" not in source


def test_remote_probe_does_not_ingest_or_link():
    source = inspect.getsource(supplier_remote_sample)
    for forbidden in ("db.add(", "db.commit(", "link_supplier_candidate(", "ingest_supplier_catalog_item("):
        assert forbidden not in source
