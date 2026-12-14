from __future__ import annotations

import hashlib
from pathlib import Path

from scripts import postgres_backup as backup


def test_sha256_and_manifest_path(tmp_path: Path):
    path = tmp_path / "sample.dump"
    path.write_bytes(b"autoseller-backup")
    expected = hashlib.sha256(b"autoseller-backup").hexdigest()

    assert backup._sha256(path) == expected
    assert backup._manifest_path(path).name == "sample.dump.json"


def test_temp_restore_database_name_is_safe_and_bounded():
    name = backup._safe_temp_database_name()
    assert name.startswith("autoseller_restore_verify_")
    assert len(name) <= 63
    assert all(ch.isalnum() or ch == "_" for ch in name)
