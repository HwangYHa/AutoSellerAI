from __future__ import annotations

from scripts import order_sync_live_e2e as verifier


class FakeRedis:
    def __init__(self, *, acquire=True):
        self.acquire = acquire
        self.value = None
        self.deleted = []

    def set(self, key, value, *, nx=False, ex=None):
        if not self.acquire:
            return False
        self.value = value
        return True

    def get(self, key):
        return self.value

    def delete(self, key):
        self.deleted.append(key)
        self.value = None
        return 1


def _patch_common(monkeypatch, snapshots, *, queue="order.collect", plaintext=0, replay_orders=0, replay_items=0):
    redis = FakeRedis()
    captured = {}

    monkeypatch.setattr(verifier, "_redis", lambda: redis)
    monkeypatch.setattr(verifier, "ensure_default_scheduler_rules", lambda: None)
    monkeypatch.setattr(
        verifier,
        "prune_missing_failed_registry_entries",
        lambda _redis: {
            "ok": True,
            "checked": 13,
            "removed": 4,
            "removed_by_queue": {"sync": ["ghost-job"]},
            "errors": {},
        },
    )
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
        "queue_name": queue,
        "status": "succeeded",
        "progress_pct": 100,
        "error": "",
    })
    monkeypatch.setattr(verifier, "pii_protection_status", lambda: {
        "key_configured": True,
        "plaintext_values": plaintext,
        "encrypted_values": 15,
        "tables": {
            "os_sales_orders": {
                "rows": 4,
                "plaintext_values": plaintext,
                "encrypted_values": 10,
            },
            "platform_orders": {
                "rows": 4,
                "plaintext_values": 0,
                "encrypted_values": 5,
            },
        },
    })
    monkeypatch.setattr(verifier, "migrate_legacy_to_os", lambda: {
        "ok": True,
        "new_orders": replay_orders,
        "new_order_items": replay_items,
        "new_settlements": 0,
    })
    return redis, captured


def test_live_order_sync_verifier_requires_order_collect_zero_plaintext_and_idempotency(monkeypatch):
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
        {
            "platform_orders": 4,
            "platform_orders_unlinked": 0,
            "canonical_orders": 4,
            "canonical_order_items": 3,
            "canonical_items_unlinked": 0,
        },
    ])
    redis, captured = _patch_common(monkeypatch, snapshots)

    result = verifier.run(hours=24, timeout_seconds=10)

    assert result["ok"] is True
    assert result["queue"] == "order.collect"
    assert result["count_delta"]["platform_orders"] == 1
    assert result["count_delta"]["canonical_orders"] == 1
    assert result["idempotency"]["ok"] is True
    assert result["idempotency"]["bridge_replay_new_orders"] == 0
    assert result["idempotency"]["bridge_replay_new_order_items"] == 0
    assert result["pii"]["plaintext_values"] == 0
    assert result["registry_cleanup"]["removed"] == 4
    assert result["marketplace_mutations_performed"] == 0
    assert result["pii_emitted"] is False
    assert captured["task_type"] == "order_sync"
    assert captured["payload"] == {"hours": 24}
    assert captured["queue_name"] == "auto"
    assert redis.deleted == [verifier.MAINTENANCE_RESET_KEY]


def test_live_order_sync_verifier_fails_closed_on_wrong_queue(monkeypatch):
    state = {
        "platform_orders": 0,
        "platform_orders_unlinked": 0,
        "canonical_orders": 0,
        "canonical_order_items": 0,
        "canonical_items_unlinked": 0,
    }
    snapshots = iter([dict(state), dict(state), dict(state)])
    _patch_common(monkeypatch, snapshots, queue="sync")

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["queue"] == "sync"
    assert result["idempotency"]["ok"] is True
    assert result["marketplace_mutations_performed"] == 0


def test_live_order_sync_verifier_fails_when_plaintext_pii_remains(monkeypatch):
    state = {
        "platform_orders": 1,
        "platform_orders_unlinked": 0,
        "canonical_orders": 1,
        "canonical_order_items": 1,
        "canonical_items_unlinked": 0,
    }
    snapshots = iter([dict(state), dict(state), dict(state)])
    _patch_common(monkeypatch, snapshots, plaintext=1)

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["pii"]["plaintext_values"] == 1


def test_live_order_sync_verifier_fails_when_bridge_replay_is_not_idempotent(monkeypatch):
    before = {
        "platform_orders": 1,
        "platform_orders_unlinked": 0,
        "canonical_orders": 1,
        "canonical_order_items": 1,
        "canonical_items_unlinked": 0,
    }
    after = dict(before)
    replay = dict(after)
    replay["canonical_orders"] = 2
    snapshots = iter([before, after, replay])
    _patch_common(monkeypatch, snapshots, replay_orders=1)

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["idempotency"]["ok"] is False
    assert result["idempotency"]["bridge_replay_new_orders"] == 1


def test_live_order_sync_verifier_refuses_existing_maintenance_lock(monkeypatch):
    redis = FakeRedis(acquire=False)
    monkeypatch.setattr(verifier, "_redis", lambda: redis)

    result = verifier.run(hours=1, timeout_seconds=10)

    assert result["ok"] is False
    assert result["phase"] == "maintenance-lock"
    assert result["local_db_writes"] is False
    assert result["marketplace_mutations_performed"] == 0
    assert redis.deleted == []
