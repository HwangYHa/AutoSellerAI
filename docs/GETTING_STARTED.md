# AutoSellerAI Getting Started

이 문서는 새 Tenant가 AutoSellerAI Commerce OS를 안전하게 시작하기 위한 운영 순서입니다.

## 1. 최신 코드 반영

Windows PowerShell:

```powershell
cd G:\Dev\python-workspace\AutoSellerAI
git pull origin main
docker compose down
docker compose up -d --build
```

일반 업데이트에서는 PostgreSQL/Redis/SQLite named volume을 보존하기 위해 `docker compose down -v`를 사용하지 않습니다.

## 2. 서비스 상태

```powershell
docker compose ps
Invoke-RestMethod http://127.0.0.1:8001/health | ConvertTo-Json -Depth 8
```

필수 기준:

- Seller API `ready=true`
- PostgreSQL `status=ok`
- Redis `status=ok`
- 필요한 Queue에 Worker가 존재

## 3. 웹 콘솔

```text
http://localhost:3000
```

처음에는 `시작하기` 메뉴를 엽니다.

온보딩 화면은 다음을 자동 확인합니다.

1. 계정/Tenant
2. Marketplace 연결
3. Supplier 연결
4. Runtime
5. Workflow
6. Release readiness

## 4. 계정 및 권한

`계정` 화면에서 사용자와 Role을 관리합니다.

- owner: Tenant 사용자 관리 포함 전체 권한
- admin: 승인/Workflow/복구/연동 관리
- operator: 일반 운영
- viewer: 읽기 전용

마지막 활성 owner는 비활성화하거나 강등할 수 없습니다.

## 5. 판매채널 / 공급처

`연동` 화면에서 설정 상태를 확인합니다.

현재 핵심 Marketplace:

- Coupang
- SmartStore

현재 핵심 Supplier:

- OwnerClan
- OnChannel
- Domeggook / Domemai 계열

자격증명 원문은 UI에 노출하지 않습니다.

## 6. Read-only 검증

전체 Commerce API:

```powershell
python scripts\e2e_readonly_smoke.py --base-url http://127.0.0.1:8001
```

Marketplace 자격증명:

```powershell
python scripts\marketplace_credential_readonly_e2e.py --platform all --confirm-live-readonly
```

이 명령은 실제 판매자 계정에 읽기 전용으로 접근하지만 상품등록/가격/재고/송장 mutation은 하지 않습니다.

## 7. AI / Workflow

`자동화`에서 WHEN/IF/THEN Rule을 생성합니다.

위험 작업은 자동으로 외부 API를 변경하지 않고 Approval/Action Proposal 경계를 통과합니다.

`AI`에서는 자연어로 운영 데이터를 조회하고 제안을 만들 수 있습니다. 개인 전용 Owner 모드에서는 AI Agent, Workflow, Bulk Operations에 플랜 또는 일일 사용량 제한을 적용하지 않습니다.

## 8. 백업

```powershell
python scripts\postgres_backup.py backup-and-drill --output-dir backups
```

정상 기준:

```text
[restore-drill] SUCCESS
```

## 9. Production readiness

```powershell
python scripts\production_readiness.py --strict --json
```

Blocker가 1건이라도 있으면 production 승격을 진행하지 않습니다.

## 10. 문제가 발생했을 때

1. `docker compose ps`
2. `Invoke-RestMethod http://127.0.0.1:8001/health`
3. `docker compose logs seller-api --tail=200`
4. `docker compose logs seller-worker --tail=200`
5. `docker compose logs outbox-dispatcher --tail=200`

데이터 삭제형 초기화 명령은 원인 확인 전에 실행하지 않습니다.
