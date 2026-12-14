# Release Testing

AutoSellerAI의 출시 검증은 실제 판매채널 변경을 일으키는 테스트와 read-only 검증을 분리합니다.

## 1. Live read-only E2E

Docker Compose 스택이 실행 중일 때:

```powershell
python scripts\e2e_readonly_smoke.py --base-url http://127.0.0.1:8001
```

검증 범위:

- health / API meta
- Overview
- 상품 / 주문
- 발주·배송
- 재고
- 가격·마진
- 정산
- Workflow
- 연동 상태
- AI Operations
- Runtime / Observability
- Production Readiness
- 개발 Roadmap

모든 호출은 GET이며 외부 판매채널 mutation 수는 0입니다.

## 2. Concurrent API load smoke

```powershell
python scripts\load_smoke.py --base-url http://127.0.0.1:8001 --requests 100 --concurrency 10 --p95-ms 5000 --max-error-rate 0
```

출력:

- 총 요청 수
- 동시성
- 처리시간
- requests/sec
- min / mean / p50 / p95 / max latency
- HTTP status count
- error rate
- threshold 통과 여부

이 테스트는 용량 산정용 정식 부하테스트가 아니라 release regression을 잡는 **load smoke**입니다.

## 3. Marketplace sandbox contract

`tests/test_marketplace_sandbox_lifecycle.py`는 stateful sandbox client를 사용해 아래 공통 계약을 검증합니다.

```text
상품 등록
→ 현재가 조회
→ 가격 변경
→ 재고 변경
→ 송장 등록
→ 주문 수집에서 상태 확인
```

실제 쿠팡/스마트스토어 계정에는 아무 요청도 보내지 않습니다.

## 4. 실제 Marketplace credentialed E2E

실제 vendor sandbox/test 계정 또는 격리된 테스트 상품을 사용하는 credentialed E2E는 별도 단계로 유지합니다.

원칙:

- production 상품 사용 금지
- 테스트 전용 account/product ID allowlist
- mutation 테스트는 explicit flag 필요
- 가격/재고/상품등록/송장 작업은 테스트 종료 후 원복 검증
- 실제 공급처 결제/발주는 금지

## CI

GitHub Actions docker-runtime에서 매 PR마다 다음을 자동 수행합니다.

```text
Docker build
→ DB migration
→ runtime ready
→ read-only E2E
→ concurrent load smoke
→ Redis/worker check
→ PostgreSQL backup/restore drill
```
