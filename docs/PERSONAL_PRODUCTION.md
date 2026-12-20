# Personal Production Deployment

AutoSellerAI는 현재 단일 Owner가 Windows PC 한 대에서 사용하는 구조를 기본 운영 모델로 합니다. 이 문서는 외부 공개 서버가 아닌 **loopback-only 개인 Production** 배포 절차입니다.

## 네트워크 경계

호스트에 공개되는 포트는 모두 127.0.0.1에만 바인딩됩니다.

```text
127.0.0.1:3000  Commerce OS
127.0.0.1:8001  Seller API
127.0.0.1:8000  Social API
127.0.0.1:8443  Threads local proxy
```

PostgreSQL과 Redis는 호스트 포트를 공개하지 않습니다.

## 최초/일반 배포

Repository root PowerShell:

```powershell
cd G:\Dev\python-workspace\AutoSellerAI
powershell -ExecutionPolicy Bypass -File scripts\deploy_personal.ps1
```

기본 배포 흐름:

```text
main 동기화
→ 개인 Production .env 준비
→ PostgreSQL/Redis 시작
→ PostgreSQL 백업 + 실제 복구 드릴
→ 기본 PostgreSQL 비밀번호 안전 회전
→ 기존 암호문 유무 확인 후 PII Data Key 보장
→ volumes를 보존한 docker compose down
→ 이미지 build
→ 전체 서비스 기동
→ 기존 주문 PII 암호화/검증
→ Strict Production Readiness
```

이 스크립트는 `docker compose down -v`를 사용하지 않습니다.

## 인증된 E2E까지 실행

```powershell
powershell -ExecutionPolicy Bypass -File scripts\deploy_personal.ps1 -RunAuthenticatedE2E
```

실행 중 Owner 이메일/비밀번호를 입력받으며 비밀번호는 `.env`에 저장하지 않습니다. 로그인 세션은 테스트 종료 후 revoke를 시도합니다.

## 실제 판매채널 자격증명 읽기전용 검증까지 실행

```powershell
powershell -ExecutionPolicy Bypass -File scripts\deploy_personal.ps1 -RunAuthenticatedE2E -ValidateMarketplaceCredentials
```

Marketplace 검증은 실제 쿠팡/스마트스토어 판매자 API에 접근하지만 다음 안전제약을 강제합니다.

- 주문 읽기만 수행
- 최대 1건 shape 확인
- 구매자/수취인/전화/주소 등 PII 출력 금지
- 상품등록/가격/재고/송장 mutation 0건
- 실제 공급처 발주/결제 0건

## 안전 관련 옵션

`-SkipBackup`은 명시적으로 백업을 건너뜁니다. 이 경우 PII 변환도 반드시 `-SkipPiiMigration`으로 같이 건너뛰어야 하며, 스크립트가 이를 강제합니다.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\deploy_personal.ps1 -SkipBackup -SkipPiiMigration
```

일반 운영에서는 이 옵션을 권장하지 않습니다.

## PII Key 안전장치

개인 배포 자동화는 `AUTOSELLER_DATA_ENCRYPTION_KEY`가 없을 때 DB를 먼저 검사합니다.

- 기존 `enc:v1:` 주문 PII가 없으면 새 키 생성 가능
- 기존 암호문이 하나라도 있는데 키가 없으면 즉시 중단

따라서 기존 암호화 데이터를 새 키로 덮어써 복호화 불가능하게 만드는 사고를 방지합니다.

## PostgreSQL 비밀번호

`POSTGRES_PASSWORD`가 비어 있거나 `autoseller_local`이면 실행 중인 PostgreSQL role을 먼저 안전하게 rotate한 뒤 `.env`를 갱신합니다. 이미 사용자 지정 비밀번호가 있으면 보존합니다.

## 외부 HTTPS 안전 접속

Tailscale Serve로 웹 콘솔 3000 포트만 tailnet 내부 HTTPS 공유합니다. API·DB·Redis는 외부에 공개하지 않습니다. [PRIVATE_HTTPS_MOBILE.md](PRIVATE_HTTPS_MOBILE.md)를 참고하세요.

## 배포 후

```text
Commerce OS  http://127.0.0.1:3000
Release      http://127.0.0.1:3000/release
Seller API   http://127.0.0.1:8001/health
```

Strict Readiness에 Blocker가 남아 있으면 stack 자체는 실행 상태로 유지하고 스크립트가 exit code 2로 종료합니다. `/release`에서 정확한 원인과 조치 방법을 확인합니다.
