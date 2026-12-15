from __future__ import annotations

from scripts import runtime_safe_maintenance as maintenance


def _health(*, stale_queued=0, stale_running=0, sync_queued=0, sync_started=0):
    return {
        "ready": True,
        "status": "degraded",
        "database": {"status": "ok"},
        "redis": {"status": "ok"},
        "rq": {
            "worker_count": 7,
            "queues": {
                "order.collect": {
                    "status": "ok",
                    "queued": 0,
                    "started": 0,
                    "failed_registry": 0,
                    "workers": 1,
                },
                "sync": {
                    "status": "degraded",
                    "queued": sync_queued,
                    "started": sync_started,
                    "failed_registry": 13,
                    "workers": 1,
                },
            },
        },
        "tasks": {
            "active": stale_queued + stale_running,
            "stale_queued": stale_queued,
            "stale_running": stale_running,
            "failed_24h": 6,
            "orphaned_24h": 0,
        },
    }


def test_safe_runtime_maintenance_migrates_rules_and_prunes_only_safe_metadata(monkeypatch):
    rules = [
        [{"task_type": "order_sync", "enabled": True, "queue": "sync", "interval_minutes": 1}],
        [{"task_type": "order_sync", "enabled": True, "queue": "order.collect", "interval_minutes": 1}],
        [{"task_type": "order_sync", "enabled": True, "queue": "order.collect", "interval_minutes": 1}],
    ]
    monkeypatch.setattr(maintenance, "_scheduler_rules", lambda: rules.pop(0))
    monkeypatch.setattr(maintenance, "ensure_default_scheduler_rules", lambda: None)
    monkeypatch.setattr(maintenance, "_redis", lambda: object())
    monkeypatch.setattr(
        maintenance,
        "prune_missing_failed_registry_entries",
        lambda redis: {
            "ok": True,
            "checked": 13,
            "removed": 2,
            "removed_by_queue": {"sync": ["ghost-1", "ghost-2"]},
            "errors": {},
        },
    )
    monkeypatch.setattr(
        maintenance,
        "recover_stale_safe_tasks",
        lambda redis: {
            "checked": 3,
            "reconciled": 0,
            "orphaned": 3,
            "failed": 0,
        },
    )
    monkeypatch.setattr(maintenance, "get_runtime_health", lambda: _health())

    result = maintenance.run(apply_safe_recovery=True)

    assert result["ok"] is True
    assert result["operationally_stable"] is True
    assert result["scheduler"]["legacy_sync_rules"] == []
    assert result["maintenance"]["scheduler_rules_migrated"] is True
    assert result["maintenance"]["ghost_registry"]["removed"] == 2
    assert result["maintenance"]["task_recovery"]["orphaned"] == 3
    assert result["historical_failures_preserved"] is True
    assert result["dangerous_tasks_retried"] == 0
    assert result["external_mutations_performed"] == 0


def test_runtime_maintenance_read_only_mode_does_not_apply_repairs(monkeypatch):
    monkeypatch.setattr(
        maintenance,
        "_scheduler_rules",
        lambda: [{"task_type": "order_sync", "enabled": True, "queue": "sync", "interval_minutes": 1}],
    )
    monkeypatch.setattr(
        maintenance,
        "ensure_default_scheduler_rules",
        lambda: (_ for _ in ()).throw(AssertionError("must not mutate")),
    )
    monkeypatch.setattr(
        maintenance,
        "prune_missing_failed_registry_entries",
        lambda redis: (_ for _ in ()).throw(AssertionError("must not prune")),
    )
    monkeypatch.setattr(
        maintenance,
        "recover_stale_safe_tasks",
        lambda redis: (_ for _ in ()).throw(AssertionError("must not recover")),
    )
    monkeypatch.setattr(
        maintenance,
        "get_runtime_health",
        lambda: _health(stale_queued=3, sync_queued=1, sync_started=1),
    )

    result = maintenance.run(apply_safe_recovery=False)

    assert result["ok"] is True
    assert result["operationally_stable"] is False
    assert result["scheduler"]["legacy_sync_rules"] == ["order_sync"]
    assert result["maintenance"]["applied"] is False
    assert result["dangerous_tasks_retried"] == 0
    assert result["external_mutations_performed"] == 0
