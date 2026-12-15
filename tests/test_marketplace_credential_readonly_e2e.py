from __future__ import annotations

import sys

from scripts import marketplace_credential_readonly_e2e as verifier


class FakeReadonlyAdapter:
    def __init__(self):
        self.collect_calls = 0

    def collect_orders(self, *, hours_back=24, limit=100):
        self.collect_calls += 1
        return [{
            "orderId": "SECRET-ORDER-123",
            "receiverName": "홍길동",
            "receiverPhone": "010-0000-0000",
            "shippingAddress": "부산광역시 ...",
            "status": "PAYMENT_DONE",
        }][:limit]

    def publish(self, *args, **kwargs):
        raise AssertionError("publish mutation must never be called")

    def update_price(self, *args, **kwargs):
        raise AssertionError("price mutation must never be called")

    def update_stock(self, *args, **kwargs):
        raise AssertionError("stock mutation must never be called")

    def register_tracking(self, *args, **kwargs):
        raise AssertionError("tracking mutation must never be called")


def test_credentialed_e2e_emits_only_shape_not_order_values(monkeypatch):
    adapter = FakeReadonlyAdapter()
    monkeypatch.setattr(verifier, "get_marketplace_adapter", lambda *args, **kwargs: adapter)

    result = verifier.verify_platform("coupang")

    assert result["ok"] is True
    assert result["mutations_performed"] == 0
    assert result["count"] == 1
    assert "orderId" in result["first_row_keys"]
    serialized = str(result)
    assert "SECRET-ORDER-123" not in serialized
    assert "홍길동" not in serialized
    assert "010-0000-0000" not in serialized
    assert "부산광역시" not in serialized
    assert adapter.collect_calls == 1


def test_credentialed_e2e_supports_both_marketplaces_without_mutation(monkeypatch):
    adapters = {
        "coupang": FakeReadonlyAdapter(),
        "smartstore": FakeReadonlyAdapter(),
    }
    monkeypatch.setattr(
        verifier,
        "get_marketplace_adapter",
        lambda platform, **kwargs: adapters[platform],
    )

    result = verifier.run(["coupang", "smartstore"])

    assert result["ok"] is True
    assert result["mutations_performed"] == 0
    assert [row["platform"] for row in result["results"]] == ["coupang", "smartstore"]
    assert all(row["mutations_performed"] == 0 for row in result["results"])
    assert adapters["coupang"].collect_calls == 1
    assert adapters["smartstore"].collect_calls == 1


def test_cli_refuses_real_account_access_without_explicit_confirmation(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["marketplace_credential_readonly_e2e.py"])

    exit_code = verifier.main()
    output = capsys.readouterr().out

    assert exit_code == 2
    assert '"refused": true' in output.lower()
    assert '"mutations_performed": 0' in output


class FakeStrictFailureAdapter(FakeReadonlyAdapter):
    def validate_readonly_credentials(self, *, limit=1):
        raise ValueError("HTTP 401: Invalid signature")


def test_live_readonly_verifier_fails_when_strict_probe_fails(monkeypatch):
    monkeypatch.setattr(
        verifier,
        "get_marketplace_adapter",
        lambda *args, **kwargs: FakeStrictFailureAdapter(),
    )

    result = verifier.run(["coupang"])

    assert result["ok"] is False
    assert result["results"][0]["ok"] is False
    assert "Invalid signature" in result["results"][0]["error"]
    assert result["mutations_performed"] == 0
