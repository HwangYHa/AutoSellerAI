# Production Readiness Gate

AutoSellerAI는 production 승격 전에 읽기 전용 readiness gate를 실행합니다. Gate는 외부 판매채널 변경, 발주, 결제, AI 유료 호출을 수행하지 않습니다.

## CLI

Repository root에서:

```powershell
python scripts\production_readiness.py --strict
```

JSON 결과가 필요하면:

```powershell
python scripts\production_readiness.py --strict --json
```

종료 코드:

- `0`: production 승격 가능
- `2`: blocker가 있어 승격 차단

## Web console

```text
http://localhost:3000/release
```

출시 준비 화면에서 통과/경고/Blocker와 조치 방법을 확인할 수 있습니다.

## 현재 검사 항목

- `ENV=production`
- PostgreSQL source of truth
- Runtime readiness(DB/Redis/RQ/critical config)
- 비밀번호가 설정된 active owner 계정
- `SELLER_API_TOKEN` 32자 이상
- `SECRET_KEY` 32자 이상
- HTTPS 전용 session cookie
- `DEBUG=false`
- 기본값이 아닌 PostgreSQL 비밀번호
- 최소 1개 Marketplace 연결
- 최소 1개 Supplier 연결
- Sentry/OTLP 외부 관측성(권장 경고)
- PostgreSQL backup/restore tooling 존재
- 실결제 자동화 기본 안전값

## Production 승격 예시

```powershell
$env:ENV="production"
python scripts\production_readiness.py --strict
if ($LASTEXITCODE -ne 0) {
    throw "Production readiness gate failed."
}
```

Gate를 우회해서 배포하지 않는 것을 운영 원칙으로 합니다.

## 중요한 안전 원칙

- readiness 검사는 read-only입니다.
- 마켓 가격/재고/송장/상품 등록 API를 호출하지 않습니다.
- 실제 발주/결제를 실행하지 않습니다.
- 백업 복구 자체는 `scripts/postgres_backup.py backup-and-drill`로 별도 검증합니다.
