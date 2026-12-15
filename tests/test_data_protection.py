from __future__ import annotations

import base64
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db import PlatformOrder, get_db, init_db
from app.os.models import OSSalesOrder
from app.os.pii_protection import pii_protection_status
from app.os.schema import ensure_os_schema
from app.security.data_protection import (
    PREFIX,
    clear_key_cache,
    decrypt_text,
    encrypt_text,
    encryption_enabled,
)
from app.security.secrets import hydrate_secret_environment, resolve_secret


def _key(byte: int) -> str:
    return base64.urlsafe_b64encode(bytes([byte]) * 32).decode("ascii")


def test_aes_gcm_round_trip_and_random_nonce(monkeypatch):
    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", _key(7))
    clear_key_cache()
    try:
        first = encrypt_text("홍길동")
        second = encrypt_text("홍길동")
        assert first.startswith(PREFIX)
        assert second.startswith(PREFIX)
        assert first != second
        assert decrypt_text(first) == "홍길동"
        assert decrypt_text(second) == "홍길동"
        assert encryption_enabled() is True
    finally:
        clear_key_cache()


def test_wrong_key_fails_closed(monkeypatch):
    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", _key(1))
    clear_key_cache()
    encrypted = encrypt_text("010-1234-5678")

    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", _key(2))
    clear_key_cache()
    try:
        with pytest.raises(ValueError):
            decrypt_text(encrypted)
    finally:
        clear_key_cache()


def test_plaintext_is_backward_compatible_without_key(monkeypatch):
    monkeypatch.delenv("AUTOSELLER_DATA_ENCRYPTION_KEY", raising=False)
    clear_key_cache()
    try:
        assert encrypt_text("legacy plain") == "legacy plain"
        assert decrypt_text("legacy plain") == "legacy plain"
        assert encryption_enabled() is False
    finally:
        clear_key_cache()


def test_order_pii_is_encrypted_at_rest_and_decrypted_by_orm(monkeypatch):
    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", _key(3))
    clear_key_cache()
    ensure_os_schema()

    external_id = f"PII-{uuid4().hex}"
    order_id = None
    try:
        with get_db() as db:
            row = OSSalesOrder(
                tenant_id=1,
                platform="pytest",
                account_key="default",
                external_order_id=external_id,
                status="new",
                buyer_name="구매자",
                receiver_name="수취인",
                receiver_phone="010-1234-5678",
                shipping_address="부산광역시 테스트로 1",
                shipping_message="문 앞에 놓아주세요",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            order_id = int(row.id)

        with get_db() as db:
            raw = db.execute(
                text(
                    "SELECT buyer_name, receiver_name, receiver_phone, "
                    "shipping_address, shipping_message "
                    "FROM os_sales_orders WHERE id=:id"
                ),
                {"id": order_id},
            ).mappings().one()
            assert all(str(raw[name]).startswith(PREFIX) for name in raw.keys())

            row = db.get(OSSalesOrder, order_id)
            assert row is not None
            assert row.buyer_name == "구매자"
            assert row.receiver_name == "수취인"
            assert row.receiver_phone == "010-1234-5678"
            assert row.shipping_address == "부산광역시 테스트로 1"
            assert row.shipping_message == "문 앞에 놓아주세요"
    finally:
        if order_id is not None:
            with get_db() as db:
                db.execute(text("DELETE FROM os_sales_orders WHERE id=:id"), {"id": order_id})
                db.commit()
        clear_key_cache()


def test_secret_file_indirection(tmp_path: Path, monkeypatch):
    secret_path = tmp_path / "coupang-secret"
    secret_path.write_text("secret-from-file\n", encoding="utf-8")
    monkeypatch.delenv("COUPANG_SECRET_KEY", raising=False)
    monkeypatch.setenv("COUPANG_SECRET_KEY_FILE", str(secret_path))

    assert resolve_secret("COUPANG_SECRET_KEY") == "secret-from-file"

    try:
        hydrated = hydrate_secret_environment()
        assert hydrated["COUPANG_SECRET_KEY"] == str(secret_path)
        assert os.environ["COUPANG_SECRET_KEY"] == "secret-from-file"
    finally:
        os.environ.pop("COUPANG_SECRET_KEY", None)


def test_legacy_platform_order_pii_is_encrypted_at_rest_and_in_readiness(monkeypatch):
    monkeypatch.setenv("AUTOSELLER_DATA_ENCRYPTION_KEY", _key(9))
    clear_key_cache()
    init_db()

    token = uuid4().hex
    item_id = f"LEGACY-PII-{token}"
    row_id = None
    try:
        with get_db() as db:
            row = PlatformOrder(
                platform="pytest",
                platform_order_id=f"ORDER-{token}",
                platform_item_id=item_id,
                product_name="PII legacy test",
                quantity=1,
                unit_price=10000,
                buyer_name="레거시 구매자",
                receiver_name="레거시 수취인",
                receiver_phone="010-9999-8888",
                shipping_address="부산광역시 레거시 주소",
                shipping_message="경비실",
                status="new",
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            row_id = int(row.id)

        with get_db() as db:
            raw = db.execute(
                text(
                    "SELECT buyer_name,receiver_name,receiver_phone,"
                    "shipping_address,shipping_message "
                    "FROM platform_orders WHERE id=:id"
                ),
                {"id": row_id},
            ).mappings().one()
            assert all(str(raw[name]).startswith(PREFIX) for name in raw.keys())

            row = db.get(PlatformOrder, row_id)
            assert row is not None
            assert row.buyer_name == "레거시 구매자"
            assert row.receiver_name == "레거시 수취인"
            assert row.receiver_phone == "010-9999-8888"
            assert row.shipping_address == "부산광역시 레거시 주소"
            assert row.shipping_message == "경비실"

        status = pii_protection_status()
        assert status["key_configured"] is True
        assert "platform_orders" in status["tables"]
        assert status["tables"]["platform_orders"]["encrypted_values"] >= 5
    finally:
        if row_id is not None:
            with get_db() as db:
                db.execute(text("DELETE FROM platform_orders WHERE id=:id"), {"id": row_id})
                db.commit()
        clear_key_cache()
