from __future__ import annotations

from scripts.load_smoke import percentile


def test_percentile_uses_nearest_rank():
    values = [1, 2, 3, 4, 5, 100]
    assert percentile(values, 50) == 3.0
    assert percentile(values, 95) == 100.0
    assert percentile([], 95) == 0.0
