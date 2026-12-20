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


def test_remote_probe_classification_rejects_unknown_remote_facts():
    from types import SimpleNamespace
    from app.os.supplier_live_audit import classify_supplier_remote_offer
    remote = SimpleNamespace(raw_id="CH123", supply_price=5000)
    status, issues = classify_supplier_remote_offer(
        raw_id="CH123", saved_price=5000, saved_shipping=3000,
        saved_stock=10, saved_moq=1, remote=remote,
        evidence={"price_known": True, "stock_known": False,
                  "shipping_fee_known": True, "moq_known": False,
                  "variant_identity_verified": True},
        saved_evidence={"price_known": True, "shipping_fee_known": True,
                  "stock_known": True, "moq_known": True, "variant_identity_verified": True},
    )
    assert status == "INCOMPLETE_REMOTE"
    assert "stock_known" in issues


def test_remote_probe_classification_fails_closed_on_missing_saved_data():
    from types import SimpleNamespace
    from app.os.supplier_live_audit import classify_supplier_remote_offer
    remote = SimpleNamespace(raw_id="CH123", supply_price=5000)
    evidence = {"price_known": True, "shipping_fee_known": True,
                "shipping_fee_krw": 3000, "stock_known": True,
                "stock_qty": 20, "moq_known": True, "moq": 1,
                "variant_identity_verified": True}
    status, issues = classify_supplier_remote_offer(
        raw_id="CH123", saved_price=0, saved_shipping=None,
        saved_stock=None, saved_moq=None, remote=remote, evidence=evidence,
        saved_evidence={"price_known": True, "shipping_fee_known": True,
                  "stock_known": True, "moq_known": True, "variant_identity_verified": True},
    )
    assert status == "INCOMPLETE_SAVED"
    assert "shipping_fee_krw" in issues


def test_remote_probe_classification_compares_every_commercial_fact():
    from types import SimpleNamespace
    from app.os.supplier_live_audit import classify_supplier_remote_offer
    remote = SimpleNamespace(raw_id="CH123", supply_price=5000)
    evidence = {"price_known": True, "shipping_fee_known": True,
                "shipping_fee_krw": 3000, "stock_known": True,
                "stock_qty": 20, "moq_known": True, "moq": 1,
                "variant_identity_verified": True}
    basic = dict(raw_id="CH123", saved_price=5000, saved_shipping=3000,
                 saved_stock=20, saved_moq=1, remote=remote, evidence=evidence,
                 saved_evidence={"price_known": True, "shipping_fee_known": True,
                  "stock_known": True, "moq_known": True, "variant_identity_verified": True})
    assert classify_supplier_remote_offer(**basic) == ("MATCH", [])
    basic["saved_shipping"] = 2500
    assert classify_supplier_remote_offer(**basic) == ("DIFFERENT", ["shipping_fee_krw"])
    basic["saved_shipping"] = 3000
    basic["saved_moq"] = 2
    assert classify_supplier_remote_offer(**basic) == ("DIFFERENT", ["moq"])


def test_stored_zero_without_known_flag_does_not_pass_matching_gate():
    from types import SimpleNamespace
    from app.os.supplier_live_audit import classify_supplier_remote_offer
    remote = SimpleNamespace(raw_id="CH123", supply_price=5000)
    status, issues = classify_supplier_remote_offer(
        raw_id="CH123", saved_price=5000, saved_shipping=0,
        saved_stock=20, saved_moq=1, remote=remote,
        evidence={"price_known": True, "shipping_fee_known": True,
                  "shipping_fee_krw": 0, "stock_known": True,
                  "stock_qty": 20, "moq_known": True, "moq": 1,
                  "variant_identity_verified": True},
        saved_evidence={"price_known": True, "shipping_fee_known": False,
                        "stock_known": True, "moq_known": True,
                        "variant_identity_verified": True},
    )
    assert status == "INCOMPLETE_SAVED"
    assert "shipping_fee_known" in issues
