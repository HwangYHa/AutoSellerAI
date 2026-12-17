from __future__ import annotations

import pytest

from app.scheduler.jobs import (
    LEGACY_EXTERNAL_MUTATION_JOBS,
    job_auto_replace,
    job_onchannel_approval_monitor,
    job_pipeline_auto,
    job_price_sync,
    job_stock_sync,
    job_stockout_scan,
)


@pytest.mark.parametrize(
    ("job_id", "fn"),
    [
        ("pipeline_auto", job_pipeline_auto),
        ("stock_sync", job_stock_sync),
        ("price_sync", job_price_sync),
        ("onchannel_approval_monitor", job_onchannel_approval_monitor),
        ("auto_replace", job_auto_replace),
        ("stockout_scan", job_stockout_scan),
    ],
)
def test_legacy_scheduler_external_mutations_are_hard_blocked(job_id, fn):
    assert job_id in LEGACY_EXTERNAL_MUTATION_JOBS
    with pytest.raises(RuntimeError, match="LEGACY_MUTATION_BLOCKED"):
        fn()
