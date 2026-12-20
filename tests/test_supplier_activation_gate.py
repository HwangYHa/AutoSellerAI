from __future__ import annotations

from scripts.activate_supplier_refresh import activation_blockers
from app.os.supplier_live_audit import SUPPORTED


def _remote(status="MATCH"):
    return {"read_only": True, "results": [
        {"supplier": code, "status": status}
        for code in sorted(SUPPORTED)
    ]}


def test_gate_accepts_every_verified_supplier():
    assert activation_blockers({"read_only": True, "cross_product_duplicate_count": 0}, _remote()) == []


def test_gate_rejects_duplicate_identity():
    blockers = activation_blockers({"read_only": True, "cross_product_duplicate_count": 1}, _remote())
    assert "CROSS_PRODUCT_SUPPLIER_IDENTITY_COLLISION" in blockers


def test_gate_rejects_unavailable_and_unverified_supplier():
    code = sorted(SUPPORTED)[0]
    remote = _remote()
    remote["results"][0]["status"] = "UNCONFIGURED"
    assert f"{code}:UNCONFIGURED" in activation_blockers(
        {"read_only": True, "cross_product_duplicate_count": 0}, remote
    )


def test_gate_rejects_price_mismatch_even_if_db_is_healthy():
    result = activation_blockers(
        {"read_only": True, "cross_product_duplicate_count": 0}, _remote("DIFFERENT")
    )
    assert len(result) == len(SUPPORTED)
