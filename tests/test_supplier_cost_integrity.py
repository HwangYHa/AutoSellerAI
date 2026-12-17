from types import SimpleNamespace

from app.os.cost_integrity import (
    AMOUNT_MISMATCH_CODE,
    preserve_approved_cost_split,
)


def _fulfillment(*, supply=10000, shipping=3000):
    return SimpleNamespace(
        supply_cost_krw=supply,
        shipping_cost_krw=shipping,
        failure_code="",
        failure_message="",
    )


def test_supplier_total_does_not_overwrite_supply_cost_or_double_count_shipping():
    row = _fulfillment()

    mismatch = preserve_approved_cost_split(
        row,
        expected_supply_krw=10000,
        expected_shipping_krw=3000,
        actual_total_krw=13000,
        source="pytest",
    )

    assert mismatch is False
    assert row.supply_cost_krw == 10000
    assert row.shipping_cost_krw == 3000
    assert row.supply_cost_krw + row.shipping_cost_krw == 13000
    assert row.failure_code == ""


def test_supplier_amount_mismatch_is_flagged_without_corrupting_cost_split():
    row = _fulfillment()

    mismatch = preserve_approved_cost_split(
        row,
        expected_supply_krw=10000,
        expected_shipping_krw=3000,
        actual_total_krw=13500,
        source="pytest",
    )

    assert mismatch is True
    assert row.supply_cost_krw == 10000
    assert row.shipping_cost_krw == 3000
    assert row.failure_code == AMOUNT_MISMATCH_CODE
    assert "13,500" in row.failure_message
    assert "13,000" in row.failure_message


def test_matching_total_clears_previous_amount_mismatch_only():
    row = _fulfillment()
    row.failure_code = AMOUNT_MISMATCH_CODE
    row.failure_message = "old mismatch"

    mismatch = preserve_approved_cost_split(
        row,
        expected_supply_krw=10000,
        expected_shipping_krw=3000,
        actual_total_krw=13000,
        source="pytest",
    )

    assert mismatch is False
    assert row.failure_code == ""
    assert row.failure_message == ""
