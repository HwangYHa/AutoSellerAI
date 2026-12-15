"""Application-level data protection for AutoSellerAI PII.

Encrypted values are encoded as: enc:v1:<urlsafe-base64(nonce+ciphertext+tag)>
Existing plaintext remains readable during migration. New writes are encrypted
whenever AUTOSELLER_DATA_ENCRYPTION_KEY is configured.
"""
from __future__ import annotations

import base64
import os
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.types import Text, TypeDecorator

from app.security.secrets import resolve_secret


PREFIX = "enc:v1:"
_AAD = b"AutoSellerAI:PII:v1"


class EncryptionKeyUnavailable(RuntimeError):
    pass


def _decode_key(raw: str) -> bytes:
    value = str(raw or "").strip()
    if not value:
        raise EncryptionKeyUnavailable("AUTOSELLER_DATA_ENCRYPTION_KEY가 설정되지 않았습니다.")
    try:
        key = base64.urlsafe_b64decode(value.encode("ascii"))
    except Exception as exc:
        raise EncryptionKeyUnavailable("PII 암호화 키 형식이 올바르지 않습니다.") from exc
    if len(key) != 32:
        raise EncryptionKeyUnavailable("PII 암호화 키는 base64 인코딩된 32-byte 키여야 합니다.")
    return key


@lru_cache(maxsize=1)
def encryption_key() -> bytes | None:
    raw = resolve_secret("AUTOSELLER_DATA_ENCRYPTION_KEY", "").strip()
    if not raw:
        return None
    return _decode_key(raw)


def encryption_enabled() -> bool:
    return encryption_key() is not None


def clear_key_cache() -> None:
    encryption_key.cache_clear()


def encrypt_text(value: str) -> str:
    text = str(value or "")
    if not text or text.startswith(PREFIX):
        return text
    key = encryption_key()
    if key is None:
        return text
    nonce = os.urandom(12)
    encrypted = AESGCM(key).encrypt(nonce, text.encode("utf-8"), _AAD)
    payload = base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")
    return PREFIX + payload


def decrypt_text(value: str) -> str:
    text = str(value or "")
    if not text or not text.startswith(PREFIX):
        return text
    key = encryption_key()
    if key is None:
        raise EncryptionKeyUnavailable(
            "암호화된 PII를 읽으려면 AUTOSELLER_DATA_ENCRYPTION_KEY가 필요합니다."
        )
    try:
        payload = base64.urlsafe_b64decode(text[len(PREFIX):].encode("ascii"))
        nonce, encrypted = payload[:12], payload[12:]
        return AESGCM(key).decrypt(nonce, encrypted, _AAD).decode("utf-8")
    except EncryptionKeyUnavailable:
        raise
    except Exception as exc:
        raise ValueError("PII 암호문 검증/복호화에 실패했습니다.") from exc


def is_encrypted(value: str) -> bool:
    return str(value or "").startswith(PREFIX)


class EncryptedText(TypeDecorator):
    """Transparent AES-GCM protected text column.

    Plaintext rows remain readable for zero-downtime migration. If a key is
    configured, any subsequent write is encrypted automatically.
    """

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return ""
        return encrypt_text(str(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return ""
        return decrypt_text(str(value))
