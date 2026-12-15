# Secrets & PII Data Protection

AutoSellerAI는 개인 전용 Owner 운영에서도 판매채널/공급처 자격증명과 고객 주문 개인정보를 분리해서 보호합니다.

## 1. 주문 PII 암호화

다음 canonical 주문 필드는 AES-256-GCM으로 application-level encryption을 지원합니다.

- 구매자 이름
- 수취인 이름
- 수취인 전화번호
- 배송 주소
- 배송 메시지

DB에는 `enc:v1:<ciphertext>` 형식으로 저장되고 ORM/API 내부에서는 올바른 키가 있을 때 자동 복호화됩니다.

## 2. 암호화 키 생성

PowerShell:

```powershell
cd G:\Dev\python-workspace\AutoSellerAI
python scripts\generate_data_key.py
```

출력된 값은 비밀번호처럼 취급하며 Git, 채팅, 로그에 올리지 않습니다.

로컬 `.env` 방식:

```dotenv
AUTOSELLER_DATA_ENCRYPTION_KEY=<생성된 값>
```

파일 주입 방식:

```dotenv
AUTOSELLER_DATA_ENCRYPTION_KEY_FILE=/run/secrets/autoseller_data_key
```

## 3. Secret 파일 주입

주요 API key/password/token은 `<NAME>_FILE`을 지원합니다.

```dotenv
COUPANG_SECRET_KEY_FILE=/run/secrets/coupang_secret_key
NAVER_CLIENT_SECRET_FILE=/run/secrets/naver_client_secret
CLAUDE_API_KEY_FILE=/run/secrets/claude_api_key
```

직접 환경변수 값이 존재하면 직접 값이 우선하고, 비어 있으면 파일 내용을 읽습니다.

## 4. 기존 주문 평문 PII 암호화

먼저 백업과 복구 드릴을 수행합니다.

```powershell
python scripts\postgres_backup.py backup-and-drill --output-dir backups
```

그 다음 최신 schema를 적용하고 dry-run → 실제 변환 → 검증 순서로 실행합니다.

```powershell
docker compose exec -T seller-api python scripts/encrypt_order_pii.py --dry-run
docker compose exec -T seller-api python scripts/encrypt_order_pii.py
docker compose exec -T seller-api python scripts/encrypt_order_pii.py --verify
```

정상 기준은 `ok=true`, `plaintext_values=0` 입니다.

## 5. 키 분실 주의

AES-GCM 키를 잃어버리면 이미 암호화된 주문 PII를 복호화할 수 없습니다. DB 백업과 별도로 키를 안전한 오프라인 위치에 백업해야 하며, DB 백업과 키를 같은 위치에 함께 보관하지 않는 것을 권장합니다.

## 6. Production Readiness

Production Gate는 PII 암호화 키 미설정과 기존 주문 PII 평문 잔존을 Blocker로 검사합니다.
