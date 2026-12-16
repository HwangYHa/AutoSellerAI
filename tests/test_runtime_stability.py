from datetime import datetime, timedelta
from uuid import uuid4

from app.db import get_db
from app.os.models import OSBackgroundTask
from app.os.runtime_health import QUEUE_NAMES, _task_journal_health, _worst, get_runtime_health
from app.os.schema import ensure_os_schema
from app.os.saas_models import OSTenant
from app.os.task_recovery import prune_missing_failed_registry_entries, recover_stale_safe_tasks


def _task(task_type: str, status: str, created_at: datetime) -> OSBackgroundTask:
    return OSBackgroundTask(
        task_key=uuid4().hex,
        task_type=task_type,
        queue_name="dangerous" if task_type == "listing_publish" else "sync",
        dedupe_key=f"test:{uuid4().hex}",
        status=status,
        payload_json="{}",
        created_at=created_at,
        started_at=created_at if status == "running" else None,
    )


def test_runtime_health_uses_worst_component_status():
    assert _worst("ok", "ok") == "ok"
    assert _worst("ok", "degraded") == "degraded"
    assert _worst("degraded", "down", "ok") == "down"


def test_recovery_marks_only_missing_safe_tasks_orphaned():
    ensure_os_schema()
    now = datetime.utcnow()
    safe = _task("order_sync", "queued", now - timedelta(minutes=30))
    dangerous = _task("listing_publish", "queued", now - timedelta(minutes=30))

    with get_db() as db:
        db.add_all([safe, dangerous])
        db.commit()
        db.refresh(safe)
        db.refresh(dangerous)
        safe_id = safe.id
        dangerous_id = dangerous.id

    try:
        result = recover_stale_safe_tasks(
            redis=object(),
            now=now,
            job_snapshot=lambda _redis, _job_id: {"exists": False, "status": "missing"},
        )
        assert safe_id in result["orphaned_task_ids"]
        assert dangerous_id not in result["orphaned_task_ids"]
        assert result["failed"] == 0

        with get_db() as db:
            safe_row = db.get(OSBackgroundTask, safe_id)
            dangerous_row = db.get(OSBackgroundTask, dangerous_id)
            assert safe_row.status == "orphaned"
            assert "자동 복구" in safe_row.error
            assert dangerous_row.status == "queued"
    finally:
        with get_db() as db:
            for task_id in (safe_id, dangerous_id):
                row = db.get(OSBackgroundTask, task_id)
                if row:
                    db.delete(row)
            db.commit()


def test_recovery_keeps_safe_task_when_rq_job_is_active():
    ensure_os_schema()
    now = datetime.utcnow()
    safe = _task("data_reconcile", "running", now - timedelta(minutes=60))

    with get_db() as db:
        db.add(safe)
        db.commit()
        db.refresh(safe)
        task_id = safe.id

    try:
        result = recover_stale_safe_tasks(
            redis=object(),
            now=now,
            job_snapshot=lambda _redis, _job_id: {"exists": True, "status": "started"},
        )
        assert result["orphaned"] == 0
        assert result["failed"] == 0
        assert task_id in result["kept_active"]
        with get_db() as db:
            assert db.get(OSBackgroundTask, task_id).status == "running"
    finally:
        with get_db() as db:
            row = db.get(OSBackgroundTask, task_id)
            if row:
                db.delete(row)
            db.commit()



def test_runtime_health_tracks_commerce_os_v4_domain_queues():
    required = {
        "marketplace.sync",
        "order.collect",
        "procurement",
        "fulfillment",
        "inventory",
        "pricing",
        "settlement",
        "notification",
        "dangerous",
        "threads",
        "image",
    }
    assert required <= set(QUEUE_NAMES)


def test_runtime_readiness_ignores_advisory_degradation(monkeypatch):
    import app.os.runtime_health as runtime

    class FakeRedis:
        def ping(self):
            return True

    monkeypatch.setattr(runtime, "_database_health", lambda: {"status": "ok"})
    monkeypatch.setattr(runtime, "_redis", lambda: FakeRedis())
    monkeypatch.setattr(runtime, "_queue_health", lambda _redis: {"status": "ok", "queues": {}})
    monkeypatch.setattr(
        runtime,
        "_task_journal_health",
        lambda: {"status": "degraded", "reason": "recent historical failures"},
    )
    monkeypatch.setattr(
        runtime,
        "_configuration_health",
        lambda: {
            "status": "degraded",
            "missing_or_invalid": ["smartstore"],
            "critical_missing": [],
        },
    )

    result = get_runtime_health()

    assert result["status"] == "degraded"
    assert result["ok"] is True
    assert result["ready"] is True


def test_runtime_readiness_fails_on_critical_component_down(monkeypatch):
    import app.os.runtime_health as runtime

    class FakeRedis:
        def ping(self):
            return True

    monkeypatch.setattr(runtime, "_database_health", lambda: {"status": "down"})
    monkeypatch.setattr(runtime, "_redis", lambda: FakeRedis())
    monkeypatch.setattr(runtime, "_queue_health", lambda _redis: {"status": "ok", "queues": {}})
    monkeypatch.setattr(runtime, "_task_journal_health", lambda: {"status": "ok"})
    monkeypatch.setattr(
        runtime,
        "_configuration_health",
        lambda: {"status": "ok", "missing_or_invalid": [], "critical_missing": []},
    )

    result = get_runtime_health()

    assert result["status"] == "down"
    assert result["ok"] is False
    assert result["ready"] is False



def test_stale_running_task_is_operator_degradation_not_runtime_down():
    ensure_os_schema()
    now = datetime.utcnow()
    stale = _task("fulfillment_cycle", "running", now - timedelta(minutes=90))
    with get_db() as db:
        db.add(stale)
        db.commit()
        db.refresh(stale)
        task_id = int(stale.id)

    try:
        health = _task_journal_health()
        assert health["status"] == "degraded"
        assert health["stale_running"] >= 1
        assert health["requires_operator_attention"] is True
    finally:
        with get_db() as db:
            row = db.get(OSBackgroundTask, task_id)
            if row:
                db.delete(row)
            db.commit()


def test_recovery_can_be_scoped_to_one_tenant():
    ensure_os_schema()
    now = datetime.utcnow()
    tenant_one = _task("claim_sync", "queued", now - timedelta(minutes=30))
    tenant_two = _task("settlement_sync", "queued", now - timedelta(minutes=30))
    tenant_one.tenant_id = 1

    with get_db() as db:
        other_tenant = OSTenant(
            slug=f"recovery-{uuid4().hex}",
            name="recovery isolation tenant",
            status="active",
            settings_json="{}",
        )
        db.add(other_tenant)
        db.flush()
        other_tenant_id = int(other_tenant.id)
        tenant_two.tenant_id = other_tenant_id
        db.add_all([tenant_one, tenant_two])
        db.commit()
        db.refresh(tenant_one)
        db.refresh(tenant_two)
        one_id = int(tenant_one.id)
        two_id = int(tenant_two.id)

    try:
        result = recover_stale_safe_tasks(
            redis=object(),
            now=now,
            tenant_id=1,
            job_snapshot=lambda _redis, _job_id: {"exists": False, "status": "missing"},
        )
        assert one_id in result["orphaned_task_ids"]
        assert two_id not in result["orphaned_task_ids"]
        with get_db() as db:
            assert db.get(OSBackgroundTask, one_id).status == "orphaned"
            assert db.get(OSBackgroundTask, two_id).status == "queued"
    finally:
        with get_db() as db:
            for task_id in (one_id, two_id):
                row = db.get(OSBackgroundTask, task_id)
                if row:
                    db.delete(row)
            tenant = db.get(OSTenant, other_tenant_id)
            if tenant:
                db.delete(tenant)
            db.commit()


def test_prune_missing_failed_registry_entries_removes_only_ghost_jobs(monkeypatch):
    import app.os.task_recovery as recovery
    from rq.exceptions import NoSuchJobError

    class FakeRegistry:
        removed = []

        def __init__(self, name, connection):
            self.name = name

        def get_job_ids(self, start=0, end=-1, cleanup=True):
            return ["live-job", "ghost-job"]

        def remove(self, job_id, delete_job=False):
            assert delete_job is False
            self.removed.append(job_id)

    monkeypatch.setattr(recovery, "FailedJobRegistry", FakeRegistry)

    def fake_fetch(job_id, connection):
        if job_id == "ghost-job":
            raise NoSuchJobError
        return object()

    monkeypatch.setattr(recovery.Job, "fetch", staticmethod(fake_fetch))

    result = prune_missing_failed_registry_entries(
        redis=object(),
        queue_names=["sync"],
    )

    assert result["ok"] is True
    assert result["checked"] == 2
    assert result["removed"] == 1
    assert result["removed_by_queue"]["sync"] == ["ghost-job"]
    assert FakeRegistry.removed == ["ghost-job"]


def test_queue_health_treats_failed_registry_as_historical_advisory(monkeypatch):
    import app.os.runtime_health as runtime

    class FakeWorker:
        name = "worker-1"
        queues = [type("QueueRef", (), {"name": name})() for name in runtime.QUEUE_NAMES]

    class FakeQueue:
        def __init__(self, name, connection):
            self.name = name
            self.count = 0

    class FakeStartedRegistry:
        def __init__(self, name, connection):
            self.name = name
            self.count = 0

    class FakeFailedRegistry:
        def __init__(self, name, connection):
            self.name = name
            self.count = 13 if name == "sync" else 0

    monkeypatch.setattr(runtime.Worker, "all", staticmethod(lambda connection: [FakeWorker()]))
    monkeypatch.setattr(runtime, "Queue", FakeQueue)
    monkeypatch.setattr(runtime, "StartedJobRegistry", FakeStartedRegistry)
    monkeypatch.setattr(runtime, "FailedJobRegistry", FakeFailedRegistry)

    result = runtime._queue_health(object())

    assert result["status"] == "ok"
    assert result["queues"]["sync"]["status"] == "ok"
    assert result["queues"]["sync"]["failed_registry"] == 13
