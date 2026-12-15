"""Safely rotate the local Docker PostgreSQL autoseller role password."""
from __future__ import annotations

import argparse
import secrets
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values, set_key


def _run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(args, text=True, check=check)


def _wait_postgres(timeout: int = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        result = subprocess.run(
            ["docker", "compose", "exec", "-T", "postgres", "pg_isready", "-U", "autoseller", "-d", "autoseller"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode == 0:
            return
        time.sleep(2)
    raise RuntimeError("PostgreSQL did not become ready.")


def rotate(env_path: Path, *, force: bool = False) -> dict:
    if not env_path.exists():
        raise FileNotFoundError(f"Missing env file: {env_path}")
    values = dotenv_values(env_path)
    current = str(values.get("POSTGRES_PASSWORD") or "").strip()
    needs = force or not current or current == "autoseller_local"
    if not needs:
        return {"ok": True, "rotated": False, "reason": "custom password already configured"}

    _run(["docker", "compose", "up", "-d", "postgres"])
    _wait_postgres()

    password = secrets.token_urlsafe(32)
    # token_urlsafe contains no single quotes, making this SQL literal safe.
    sql = f"ALTER ROLE autoseller WITH PASSWORD '{password}';"
    _run([
        "docker", "compose", "exec", "-T", "postgres",
        "psql", "-U", "autoseller", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql,
    ])

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = env_path.with_name(env_path.name + f".bak.pg.{stamp}")
    shutil.copy2(env_path, backup)
    set_key(str(env_path), "POSTGRES_PASSWORD", password, quote_mode="never")
    return {"ok": True, "rotated": True, "backup": str(backup)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Rotate AutoSellerAI local PostgreSQL password")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--apply-if-default", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if not args.apply_if_default and not args.force:
        print("Refusing to change PostgreSQL password without --apply-if-default or --force.")
        return 2
    result = rotate(Path(args.env_file), force=bool(args.force))
    print("rotated=" + str(result["rotated"]).lower())
    if result.get("backup"):
        print("backup=" + result["backup"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
