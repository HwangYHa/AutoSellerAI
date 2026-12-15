"""Prepare a personal-local production .env without overwriting integrations."""
from __future__ import annotations

import argparse
import base64
import secrets
import shutil
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values, set_key


def _data_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


def plan(env_path: Path) -> dict:
    values = dotenv_values(env_path) if env_path.exists() else {}
    desired = {
        "ENV": "production",
        "DEBUG": "false",
        "AUTOSELLER_DEPLOYMENT_MODE": "personal_local",
        "AUTOSELLER_BIND_HOST": "127.0.0.1",
        "AUTOSELLER_COOKIE_SECURE": "false",
    }
    generated = {}
    for name, factory in {
        "SECRET_KEY": lambda: secrets.token_urlsafe(48),
        "SELLER_API_TOKEN": lambda: secrets.token_urlsafe(48),
        "AUTOSELLER_DATA_ENCRYPTION_KEY": _data_key,
        "TRACKING_HASH_SALT": lambda: secrets.token_urlsafe(48),
    }.items():
        if not str(values.get(name) or "").strip():
            generated[name] = factory()

    changes = {}
    for name, value in desired.items():
        if str(values.get(name) or "").strip() != value:
            changes[name] = value
    changes.update(generated)

    pg = str(values.get("POSTGRES_PASSWORD") or "").strip()
    postgres_needs_rotation = (not pg) or pg == "autoseller_local"
    return {
        "changes": changes,
        "generated_secret_names": sorted(generated),
        "postgres_needs_rotation": postgres_needs_rotation,
    }


def apply(env_path: Path, template: Path) -> dict:
    if not env_path.exists():
        if not template.exists():
            raise FileNotFoundError(f"Template not found: {template}")
        shutil.copy2(template, env_path)
        created = True
    else:
        created = False

    result = plan(env_path)
    backup_path = None
    if result["changes"]:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = env_path.with_name(env_path.name + f".bak.{stamp}")
        shutil.copy2(env_path, backup_path)
        for name, value in result["changes"].items():
            set_key(str(env_path), name, value, quote_mode="never")

    return {
        "ok": True,
        "created_env": created,
        "backup": str(backup_path) if backup_path else "",
        "changed_names": sorted(result["changes"]),
        "generated_secret_names": result["generated_secret_names"],
        "postgres_needs_rotation": result["postgres_needs_rotation"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize personal production environment")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--template", default=".env.example")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    env_path = Path(args.env_file)
    if not args.apply:
        if not env_path.exists():
            print("env_missing=true")
            print("run with --apply to create from .env.example")
            return 2
        result = plan(env_path)
        print("changes=" + ",".join(sorted(result["changes"])))
        print("postgres_needs_rotation=" + str(result["postgres_needs_rotation"]).lower())
        return 0

    result = apply(env_path, Path(args.template))
    print("personal environment prepared")
    print("changed=" + ",".join(result["changed_names"]))
    if result["backup"]:
        print("backup=" + result["backup"])
    print("postgres_needs_rotation=" + str(result["postgres_needs_rotation"]).lower())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
