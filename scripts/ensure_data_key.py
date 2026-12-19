"""Safely ensure a PII encryption key for personal deployment."""
from __future__ import annotations

import argparse
import base64
import secrets
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values, set_key


def _run_capture(args: list[str]) -> str:
    result = subprocess.run(args, text=True, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return (result.stdout or "").strip()


def _encrypted_value_count() -> int:
    """Count rows containing ciphertext across canonical and legacy order tables."""
    total = 0
    for table_name in ("os_sales_orders", "platform_orders"):
        exists = _run_capture([
            "docker", "compose", "exec", "-T", "postgres",
            "psql", "-U", "autoseller", "-d", "autoseller", "-tAc",
            f"SELECT to_regclass('public.{table_name}') IS NOT NULL",
        ]).lower()
        if exists not in {"t", "true", "1"}:
            continue
        sql = (
            f"SELECT COUNT(*) FROM {table_name} WHERE "
            "buyer_name LIKE 'enc:v1:%' OR receiver_name LIKE 'enc:v1:%' OR "
            "receiver_phone LIKE 'enc:v1:%' OR shipping_address LIKE 'enc:v1:%' OR "
            "shipping_message LIKE 'enc:v1:%'"
        )
        total += int(_run_capture([
            "docker", "compose", "exec", "-T", "postgres",
            "psql", "-U", "autoseller", "-d", "autoseller", "-tAc", sql,
        ]) or 0)
    return total


def ensure(env_path: Path) -> dict:
    if not env_path.exists():
        raise FileNotFoundError(f"Missing env file: {env_path}")
    values = dotenv_values(env_path)
    direct = str(values.get("AUTOSELLER_DATA_ENCRYPTION_KEY") or "").strip()
    file_ref = str(values.get("AUTOSELLER_DATA_ENCRYPTION_KEY_FILE") or "").strip()
    if direct or file_ref:
        return {"ok": True, "created": False, "reason": "key already configured"}

    if (env_path.parent / "data" / "integrations.enc").is_file():
        raise RuntimeError("저장된 연동 정보를 읽으려면 기존 데이터 암호화 키를 복구하세요.")

    encrypted = _encrypted_value_count()
    if encrypted > 0:
        raise RuntimeError(
            f"기존 암호화 주문 {encrypted}건이 있는데 PII 키가 없습니다. "
            "새 키를 생성하지 말고 기존 AUTOSELLER_DATA_ENCRYPTION_KEY를 복구하세요."
        )

    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = env_path.with_name(env_path.name + f".bak.pii.{stamp}")
    shutil.copy2(env_path, backup)
    set_key(str(env_path), "AUTOSELLER_DATA_ENCRYPTION_KEY", key, quote_mode="never")
    return {"ok": True, "created": True, "backup": str(backup)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely ensure AutoSellerAI PII data key")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not args.apply:
        print("Refusing to create a data key without --apply.")
        return 2
    result = ensure(Path(args.env_file))
    print("created=" + str(result["created"]).lower())
    if result.get("backup"):
        print("backup=" + result["backup"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
