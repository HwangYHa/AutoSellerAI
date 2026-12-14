"""Safe PostgreSQL backup and restore verification for AutoSellerAI.

Usage:
  python scripts/postgres_backup.py backup --output-dir backups
  python scripts/postgres_backup.py drill --backup backups/<file>.dump
  python scripts/postgres_backup.py backup-and-drill --output-dir backups

The drill restores into a temporary database only. It never overwrites the live
AutoSellerAI database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_DB = os.getenv("POSTGRES_DB", "autoseller")
DEFAULT_USER = os.getenv("POSTGRES_USER", "autoseller")
CONTAINER = os.getenv("POSTGRES_CONTAINER", "autoseller-postgres")
CORE_TABLES = (
    "os_tenants",
    "os_users",
    "os_products",
    "os_listings",
    "os_sales_orders",
    "os_settlement_lines",
    "os_outbox_events",
    "os_automation_rules",
)


def _run(args: list[str], *, capture: bool = False) -> str:
    result = subprocess.run(
        args,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    return (result.stdout or "").strip()


def _docker_exec(*args: str, capture: bool = False) -> str:
    return _run(["docker", "compose", "exec", "-T", "postgres", *args], capture=capture)


def _psql_scalar(database: str, sql: str) -> str:
    return _docker_exec(
        "psql",
        "-U",
        DEFAULT_USER,
        "-d",
        database,
        "-tAc",
        sql,
        capture=True,
    ).strip()


def _database_exists(database: str) -> bool:
    safe = database.replace("'", "''")
    return _psql_scalar("postgres", f"SELECT 1 FROM pg_database WHERE datname='{safe}'") == "1"


def _table_exists(database: str, table: str) -> bool:
    safe = table.replace("'", "''")
    value = _psql_scalar(database, f"SELECT to_regclass('public.{safe}') IS NOT NULL")
    return value.lower() in {"t", "true", "1"}


def _table_counts(database: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in CORE_TABLES:
        if _table_exists(database, table):
            counts[table] = int(_psql_scalar(database, f'SELECT COUNT(*) FROM "{table}"') or 0)
    return counts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_path(backup_path: Path) -> Path:
    return backup_path.with_suffix(backup_path.suffix + ".json")


def create_backup(output_dir: Path) -> tuple[Path, dict[str, Any]]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"autoseller_{timestamp}.dump"
    backup_path = output_dir / filename
    container_path = f"/tmp/{filename}"

    if not _database_exists(DEFAULT_DB):
        raise RuntimeError(f"PostgreSQL database does not exist: {DEFAULT_DB}")

    counts = _table_counts(DEFAULT_DB)
    try:
        _docker_exec(
            "pg_dump",
            "-U",
            DEFAULT_USER,
            "-d",
            DEFAULT_DB,
            "-Fc",
            "--no-owner",
            "--no-privileges",
            "-f",
            container_path,
        )
        _run(["docker", "cp", f"{CONTAINER}:{container_path}", str(backup_path)])
    finally:
        try:
            _docker_exec("rm", "-f", container_path)
        except Exception:
            pass

    size = backup_path.stat().st_size
    if size <= 0:
        raise RuntimeError("Backup file is empty.")

    manifest = {
        "format": "pg_dump_custom",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "database": DEFAULT_DB,
        "postgres_user": DEFAULT_USER,
        "backup_file": backup_path.name,
        "size_bytes": size,
        "sha256": _sha256(backup_path),
        "core_table_counts": counts,
    }
    manifest_path = _manifest_path(backup_path)
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[backup] created: {backup_path}")
    print(f"[backup] manifest: {manifest_path}")
    print(f"[backup] sha256: {manifest['sha256']}")
    return backup_path, manifest


def _safe_temp_database_name() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    raw = f"autoseller_restore_verify_{stamp}_{os.getpid()}"
    return re.sub(r"[^a-zA-Z0-9_]", "_", raw)[:63]


def _drop_database(database: str) -> None:
    safe = database.replace('"', '""')
    literal = database.replace("'", "''")
    _docker_exec(
        "psql",
        "-U",
        DEFAULT_USER,
        "-d",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        (
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname='{literal}' AND pid <> pg_backend_pid();"
        ),
    )
    _docker_exec(
        "dropdb",
        "-U",
        DEFAULT_USER,
        "--if-exists",
        safe,
    )


def verify_restore(backup_path: Path, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    if not backup_path.exists() or backup_path.stat().st_size <= 0:
        raise FileNotFoundError(f"Backup not found or empty: {backup_path}")

    manifest_path = _manifest_path(backup_path)
    if manifest is None and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = manifest or {}

    expected_sha = str(manifest.get("sha256") or "")
    actual_sha = _sha256(backup_path)
    if expected_sha and expected_sha != actual_sha:
        raise RuntimeError(
            f"Backup SHA-256 mismatch: expected={expected_sha}, actual={actual_sha}"
        )

    verify_db = _safe_temp_database_name()
    container_path = f"/tmp/{backup_path.name}"
    safe_db = verify_db.replace('"', '""')

    try:
        _drop_database(verify_db)
        _docker_exec(
            "psql",
            "-U",
            DEFAULT_USER,
            "-d",
            "postgres",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            f'CREATE DATABASE "{safe_db}";',
        )
        _run(["docker", "cp", str(backup_path), f"{CONTAINER}:{container_path}"])
        _docker_exec(
            "pg_restore",
            "-U",
            DEFAULT_USER,
            "-d",
            verify_db,
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            container_path,
        )

        restored_counts = _table_counts(verify_db)
        expected_counts = {
            str(k): int(v)
            for k, v in dict(manifest.get("core_table_counts") or {}).items()
        }
        mismatches = {
            table: {"expected": expected, "restored": restored_counts.get(table)}
            for table, expected in expected_counts.items()
            if restored_counts.get(table) != expected
        }
        if mismatches:
            raise RuntimeError(f"Restore row-count mismatch: {mismatches}")

        alembic_revision = ""
        if _table_exists(verify_db, "alembic_version"):
            alembic_revision = _psql_scalar(
                verify_db,
                "SELECT version_num FROM alembic_version LIMIT 1",
            )

        result = {
            "ok": True,
            "backup": str(backup_path),
            "sha256": actual_sha,
            "verify_database": verify_db,
            "restored_counts": restored_counts,
            "alembic_revision": alembic_revision,
        }
        print("[restore-drill] SUCCESS")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return result
    finally:
        try:
            _docker_exec("rm", "-f", container_path)
        except Exception:
            pass
        try:
            _drop_database(verify_db)
        except Exception as exc:
            print(f"[restore-drill] warning: failed to drop temp database: {exc}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="AutoSellerAI PostgreSQL backup/restore drill")
    sub = parser.add_subparsers(dest="command", required=True)

    backup_cmd = sub.add_parser("backup")
    backup_cmd.add_argument("--output-dir", default="backups")

    drill_cmd = sub.add_parser("drill")
    drill_cmd.add_argument("--backup", required=True)

    both_cmd = sub.add_parser("backup-and-drill")
    both_cmd.add_argument("--output-dir", default="backups")

    args = parser.parse_args()

    if args.command == "backup":
        create_backup(Path(args.output_dir))
        return 0
    if args.command == "drill":
        verify_restore(Path(args.backup))
        return 0

    backup_path, manifest = create_backup(Path(args.output_dir))
    verify_restore(backup_path, manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
