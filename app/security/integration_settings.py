"""Encrypted connection settings shared by the local API and all workers."""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from filelock import FileLock

from app.security.data_protection import EncryptionKeyUnavailable, decrypt_text, encrypt_text, encryption_enabled, is_encrypted

# Only these application integration fields are writable from the console.
FIELDS = {
    "coupang": ("쿠팡", {
        "coupang_access_key": "Access Key", "coupang_secret_key": "Secret Key",
        "coupang_vendor_id": "업체 코드", "coupang_vendor_user_id": "Wing 사용자 ID",
        "coupang_outbound_shipping_place_code": "출고지 코드", "coupang_return_center_code": "반품지 코드",
        "coupang_return_zip_code": "반품지 우편번호", "coupang_return_address": "반품지 주소",
        "coupang_return_address_detail": "반품지 상세 주소", "coupang_company_contact_number": "고객센터 번호",
        "coupang_return_charge": "반품 배송비", "coupang_delivery_company_code": "택배사 코드",
    }),
    "smartstore": ("네이버 스마트스토어", {
        "naver_client_id": "Commerce Client ID", "naver_client_secret": "Commerce Client Secret",
        "naver_login_id": "로그인 ID", "naver_login_pw": "로그인 비밀번호",
        "naver_after_service_phone": "A/S 전화번호", "naver_origin_area_content": "원산지 표기",
        "naver_delivery_company_code": "택배사 코드",
    }),
    "onchannel": ("온채널", {
        "onchannel_openapi_token": "OpenAPI 토큰", "onchannel_login_id": "로그인 ID",
        "onchannel_login_pw": "로그인 비밀번호",
    }),
    "ownerclan": ("오너클랜", {
        "ownerclan_username": "판매사 ID", "ownerclan_password": "판매사 비밀번호",
        "ownerclan_environment": "운영 환경 (production / sandbox)",
    }),
    "domesin": ("도매의신", {"domesin_member_id": "회원 ID", "domesin_api_key": "API 키"}),
    "domeggook": ("도매꾹", {
        "domeggook_api_key": "API 키", "domeggook_user_id": "회원 ID", "domeggook_password": "비밀번호",
    }),
    "domemai": ("도매매", {"domemai_api_key": "API 키"}),
    "naver_search": ("네이버 쇼핑·데이터랩·검색광고", {
        "naver_search_client_id": "쇼핑 검색 Client ID", "naver_search_client_secret": "쇼핑 검색 Client Secret",
        "naver_api_hub_client_id": "API Hub Client ID", "naver_api_hub_client_secret": "API Hub Client Secret",
        "naver_searchads_api_key": "검색광고 API 키", "naver_searchads_secret_key": "검색광고 Secret Key",
        "naver_searchads_customer_id": "검색광고 고객 ID",
    }),
    "openai": ("OpenAI", {"openai_api_key": "API 키"}),
    "claude": ("Claude", {"claude_api_key": "API 키"}),
    "threads": ("Threads", {
        "threads_app_id": "앱 ID", "threads_app_secret": "앱 Secret",
        "threads_oauth_redirect_uri": "OAuth 콜백 URL", "threads_user_id": "사용자 ID",
        "threads_access_token": "Access Token", "threads_verify_token": "웹훅 검증 토큰",
    }),
    "telegram": ("Telegram", {"telegram_bot_token": "봇 토큰", "telegram_chat_id": "채팅 ID"}),
    "r2": ("Cloudflare R2", {
        "r2_access_key_id": "Access Key ID", "r2_secret_access_key": "Secret Access Key",
        "r2_bucket": "버킷", "r2_endpoint": "S3 엔드포인트", "r2_region": "리전",
        "r2_object_prefix": "객체 경로", "image_cdn_base_url": "공개 이미지 URL",
        "r2_enabled": "R2 사용 (true / false)",
    }),
    "stable_diffusion": ("Stable Diffusion WebUI", {
        "sd_webui_url": "WebUI URL", "sd_webui_username": "사용자 ID", "sd_webui_password": "비밀번호",
    }),
}
ALLOWED_FIELDS = frozenset(field for _, fields in FIELDS.values() for field in fields)
MARKETPLACE_REQUIREMENTS = {
    "coupang": ("coupang_access_key", "coupang_secret_key", "coupang_vendor_id"),
    "smartstore": ("naver_client_id", "naver_client_secret"),
}


def _path() -> Path:
    return Path(os.getenv("AUTOSELLER_INTEGRATIONS_FILE", "data/integrations.enc")).resolve()


@lru_cache(maxsize=1)
def _read(path: Path, changed_ns: int, inode: int) -> dict:
    encrypted = path.read_text(encoding="utf-8")
    if not is_encrypted(encrypted):
        raise ValueError("연동 설정 파일의 암호화 형식이 올바르지 않습니다.")
    return json.loads(decrypt_text(encrypted))


def connection_overrides() -> dict:
    path = _path()
    try:
        stat = path.stat()
        return _read(path, stat.st_mtime_ns, stat.st_ino)
    except FileNotFoundError:
        return {}


def save_connection(code: str, values: dict, remove: set[str]) -> None:
    """Write one provider atomically, preserving all other provider settings."""
    if not encryption_enabled():
        raise EncryptionKeyUnavailable("연동 정보를 저장하려면 설치 시 생성하는 데이터 암호화 키가 필요합니다.")
    fields = FIELDS[code][1]
    if (values.keys() | remove) - fields.keys() or values.keys() & remove:
        raise ValueError("지원하지 않는 설정 항목입니다.")
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=10):
        updated = {**connection_overrides(), **values}
        for field in remove:
            updated.pop(field, None)
        encrypted = encrypt_text(json.dumps(updated, ensure_ascii=False))
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(encrypted)
            output.flush()
            os.fsync(output.fileno())
        try:
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
        _read.cache_clear()


def integration_value(name: str, default: str = "") -> str:
    """Apply UI settings to clients that already resolve environment values dynamically."""
    return str(connection_overrides().get(name.lower(), os.getenv(name, default)))
