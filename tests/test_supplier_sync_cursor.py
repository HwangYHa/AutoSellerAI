from __future__ import annotations

import json
from types import SimpleNamespace

from app.os.supplier_sync import cursor_from_supplier_runs


def task(source: str, next_cursor: int):
    return SimpleNamespace(result_json=json.dumps({
        "supplier_sync": {"source": source, "next_cursor": next_cursor}
    }))


def test_periodic_refresh_cursor_skips_newer_manual_syncs():
    rows = [task("manual", 5), task("auto", 123), task("auto", 80)]
    assert cursor_from_supplier_runs(rows) == 123


def test_periodic_refresh_cursor_resets_after_last_page():
    assert cursor_from_supplier_runs([task("auto", 0)]) == 0


def test_legacy_tasks_cannot_advance_cursor():
    rows = [SimpleNamespace(result_json="{}"),
            SimpleNamespace(result_json="{broken")]
    assert cursor_from_supplier_runs(rows) == 0
