from __future__ import annotations

import inspect

import scripts.order_pipeline_live_e2e as live_e2e


class FakeRedis:
    def __init__(self):
        self.set_calls = []
        self.deleted = []

    def set(self, key, value, ex=None, nx=False):
        self.set_calls.append((key, value, ex, nx))
        return True

    def get(self, key):
        for stored_key, value, _ex, _nx in reversed(self.set_calls):
            if stored_key == key and key not in self.deleted:
                return value
        return None

    def delete(self, key):
        self.deleted.append(key)
        return 1


def test_live_order_pipeline_success_is_routed_and_idempotent(monkeypatch):
    redis = FakeRedis()
    counts = iter([
        {
            "legacy_platform_orders": 3,
            "canonical_orders": 3,
            "canonical_order_items": 3,
        },
        {
            "legacy_platform_orders": 3,
            "canonical_orders": 3,
            "canonical_order_items": 3,
        },
        {
            "legacy_platform_orders": 3,
            "canonical_orders": 3,
            "canonical_order_items": 3,
        },
    ])

    monkeypatch.setattr(live_e2e, "_redis", lambda: redis)
    monkeypatch.setattr(live_e2e, "ensure_default_scheduler_rules", lambda: None)
    monkeypatch.setattr(
        live_e2e,
        "prune_missing_failed_registry_entries",
        lambda _redis: {
            "ok": True,
            "checked": 13,
            "removed": 5,
            "removed_by_queue": {"sync": ["ghost-1"]},
            "errors": {},
        },
    )
    monkeypatch.setattr(live_e2e, "_counts", lambda _tenant_id: next(counts))
    monkeypatch.setattr(
        live_e2e,
        "enqueue_task",
        lambda *args, **kwargs: {
            "ok": True,
            "task_id": 99,
            "rq_job_id": "os-task-99",
            "status": "queued",
        },
    )
    monkeypatch.setattr(
        live_e2e,
        "get_task",
        lambda task_id: {
            "id": task_id,
            "task_type": "order_sync",
            "queue_name": "order.collect",
            "status": "succeeded",
            "progress_pct": 100,
            "result": {
                "orders": {
                    "coupang": {"collected": 0, "new": 0},
                    "smartstore": {"collected": 0, "new": 0},
                    "total_new": 0,
                    "errors": [],
                },
                "bridge": {
                    "new_orders": 0,
                    "new_order_items": 0,
                    "new_settlements": 0,
                },
            },
            "error": "",
        },
    )
    monkeypatch.setattr(
        live_e2e,
        "migrate_legacy_to_os",
        lambda: {
            "ok": True,
            "new_orders": 0,
            "new_order_items": 0,
            "new_settlements": 0,
        },
    )
    monkeypatch.setattr(
        live_e2e,
        "get_runtime_health",
        lambda: {
            "ready": True,
            "status": "ok",
            "rq": {
                "queues": {
                    "order.collect": {
                        "status": "ok",
                        "queued": 0,
                        "started": 0,
                        "failed_registry": 0,
                        "workers": 1,
                    }
                }
            },
        },
    )

    result = live_e2e.run(
        tenant_id=1,
        hours_back=24,
        timeout_seconds=30,
        poll_seconds=0.01,
    )

    assert result["ok"] is True
    assert result["task"]["status"] == "succeeded"
    assert result["routing"] == {
        "expected_queue": "order.collect",
        "actual_queue": "order.collect",
        "ok": True,
    }
    assert result["idempotency"]["ok"] is True
    assert result["marketplace_mutations_performed"] == 0
    assert result["local_db_writes_performed"] is True
    assert result["privacy"]["pii_emitted"] is False
    assert redis.deleted == [live_e2e.MAINTENANCE_RESET_KEY]


def test_live_order_pipeline_rejects_wrong_queue_even_when_task_succeeds(monkeypatch):
    redis = FakeRedis()
    counts = iter([
        {
            "legacy_platform_orders": 0,
            "canonical_orders": 0,
            "canonical_order_items": 0,
        },
        {
            "legacy_platform_orders": 0,
            "canonical_orders": 0,
            "canonical_order_items": 0,
        },
        {
            "legacy_platform_orders": 0,
            "canonical_orders": 0,
            "canonical_order_items": 0,
        },
    ])

    monkeypatch.setattr(live_e2e, "_redis", lambda: redis)
    monkeypatch.setattr(live_e2e, "ensure_default_scheduler_rules", lambda: None)
    monkeypatch.setattr(
        live_e2e,
        "prune_missing_failed_registry_entries",
        lambda _redis: {"ok": True, "checked": 0, "removed": 0, "removed_by_queue": {}, "errors": {}},
    )
    monkeypatch.setattr(live_e2e, "_counts", lambda _tenant_id: next(counts))
    monkeypatch.setattr(live_e2e, "enqueue_task", lambda *args, **kwargs: {"ok": True, "task_id": 100})
    monkeypatch.setattr(
        live_e2e,
        "get_task",
        lambda _task_id: {
            "id": 100,
            "task_type": "order_sync",
            "queue_name": "sync",
            "status": "succeeded",
            "progress_pct": 100,
            "result": {"orders": {}, "bridge": {}},
            "error": "",
        },
    )
    monkeypatch.setattr(
        live_e2e,
        "migrate_legacy_to_os",
        lambda: {"ok": True, "new_orders": 0, "new_order_items": 0, "new_settlements": 0},
    )
    monkeypatch.setattr(
        live_e2e,
        "get_runtime_health",
        lambda: {"ready": True, "status": "degraded", "rq": {"queues": {}}},
    )

    result = live_e2e.run(timeout_seconds=30, poll_seconds=0.01)

    assert result["ok"] is False
    assert result["task"]["status"] == "succeeded"
    assert result["routing"]["ok"] is False
    assert result["routing"]["actual_queue"] == "sync"
    assert result["marketplace_mutations_performed"] == 0


def test_live_order_pipeline_requires_explicit_confirmation_in_cli_source():
    source = inspect.getsource(live_e2e.main)
    assert "--confirm-live-order-sync" in source
    assert "local_db_writes_performed" in source
    assert "marketplace_mutations_performed" in source


def test_live_order_pipeline_refuses_existing_maintenance_lock(monkeypatch):
    class BusyRedis(FakeRedis):
        def set(self, key, value, ex=None, nx=False):
            self.set_calls.append((key, value, ex, nx))
            return False

    redis = BusyRedis()
    monkeypatch.setattr(live_e2e, "_redis", lambda: redis)

    result = live_e2e.run(timeout_seconds=30, poll_seconds=0.01)

    assert result["ok"] is False
    assert result["phase"] == "maintenance-lock"
    assert result["local_db_writes_performed"] is False
    assert result["marketplace_mutations_performed"] == 0
