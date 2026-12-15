from __future__ import annotations

from scripts import order_sync_live_e2e as verifier


def test_live_order_sync_verifier_requires_order_collect_and_zero_plaintext(monkeypatch):
    snapshots = iter([
        {
            "platform_orders": 3,
            "platform_orders_unlinked": 0,
            "canonical_orders": 3,
            "canonical_order_items": 2,
            "canonical_items_unlinked": 0,
        },
        {
            "platform_orders": 4,
            "platform_orders_unlinked": 0,
            "canonical_orders": 4,
            "canonical_order_items": 3,
            "canonical_items_unlinked": 0,
        },
    ])
    captured = {}

    monkeypatch.setattr(verifier, "_snapshot", lambda: next(snapshots))

    def fake_enqueue(task_type, payload, *, queue_name, dedupe_key):
        captured.update({
            "task_type": task_type,
            "payload": payload,
            "queue_name": queue_name,
            "dedupe_key": dedupe_key,
        })
        return {"ok": True, "task_id": 42, "status": "queued"}

    monkeypatch.setattr(verifier, "enqueue_task", fake_enqueue)
    monkeypatch.setattr(verifier, "get_task", lambda task_id: {
        "id": task_id,
        "task_type": "order_sync",
        "queue_name": "order.collect",
        "status": "succeeded",
        "progress_pct": 100,
        "error": "",
    })
    monkeypatch.setattr(verifier, "pii_protection_status", lambda: {
        "key_configured": True,
        "plaintext_values": 0,
        "encrypted_values": 15,
        "tables": {
            "os_sales_orders": {
                "rows": 4,
                "plaintext_values": 0,
                "encrypted_values": 10,
            },
            "platform_orders": {
                "rows": 4,
                "plaintext_values": 0,
                "encrypted_values": 5,
            },
        },
    })

    result = verifier.run(hours=24, timeout_seconds=10)

    assert result["ok"] is True
    assert result["queue"] == "order.collect"
    assert result["count_delta"]["platform_orders"] == 1
    assert result["count_delta"]["canonical_orders"] == 1
    assert result["pii"]["plaintext_values"] == 0
    assert result["marketplace_mutations_performed"] == 0
    assert result["pii_emitted"] is False
    assert captured["task_type"] == "order_sync"
    assert captured["payload"] == {"hours": 24}
    assert captured["queue_name"] == "auto"


def test_live_order_sync_verifier_fails_closed_on_wrong_queue(monkeypatch):
    state = {
        "platform_orders": 0,
        "platform_orders_unlinked": 0,
        "canonical_orders": 0,
        "canonical_order_items": 0,
        "canonical_items_unlinked": 0,
    }
    monkeypatch.setattr(verifier, "_snapshot", lambda: dict(state))
    monkeypatch.setattr(
        verifier,
        "enqueue_task",
        lambda *args, **kwargs: {"ok": True, "task_id": 7, "status": "queued"},
    )
    monkeypatch.setattr(verifier, "get_task", lambda task_id: {
        "id": task_id,
        "queue_name": "sync",
        "status": "succeeded",
        "progress_pct": 100,
        "error": "",
    })
    monkeypatch.setattr(verifier, "pii_protection_status", lambda: {
        "key_configured": True,
        "plaintext_values": 0,
        "encrypted_values": 0,
        "tables": {},
    })

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["queue"] == "sync"
    assert result["marketplace_mutations_performed"] == 0


def test_live_order_sync_verifier_fails_when_plaintext_pii_remains(monkeypatch):
    state = {
        "platform_orders": 1,
        "platform_orders_unlinked": 0,
        "canonical_orders": 1,
        "canonical_order_items": 1,
        "canonical_items_unlinked": 0,
    }
    monkeypatch.setattr(verifier, "_snapshot", lambda: dict(state))
    monkeypatch.setattr(
        verifier,
        "enqueue_task",
        lambda *args, **kwargs: {"ok": True, "task_id": 8, "status": "queued"},
    )
    monkeypatch.setattr(verifier, "get_task", lambda task_id: {
        "id": task_id,
        "queue_name": "order.collect",
        "status": "succeeded",
        "progress_pct": 100,
        "error": "",
    })
    monkeypatch.setattr(verifier, "pii_protection_status", lambda: {
        "key_configured": True,
        "plaintext_values": 1,
        "encrypted_values": 9,
        "tables": {"platform_orders": {"rows": 1, "plaintext_values": 1, "encrypted_values": 4}},
    })

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["pii"]["plaintext_values"] == 1
