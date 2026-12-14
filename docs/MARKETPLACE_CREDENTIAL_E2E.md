# Credentialed Marketplace E2E: LIVE Read-Only

쿠팡은 판매자 Open API용 별도 테스트 환경을 제공하지 않고, 네이버 커머스API도 실제 스토어 기반 개발을 안내합니다. 따라서 AutoSellerAI는 "credentialed sandbox mutation E2E"를 제공하지 않습니다.

대신 실제 판매자 자격증명을 사용하되 **읽기 전용 주문 조회만** 수행하는 검증기를 제공합니다.

## 실행 전 안전 원칙

- 상품 등록 금지
- 가격 변경 금지
- 재고 변경 금지
- 송장 등록 금지
- 발주/결제 금지
- 주문 원문/구매자/수취인/전화번호/주소 출력 금지
- 최대 1건만 조회
- 명시적 `--confirm-live-readonly` 없이는 실행 거부

## 실행

쿠팡만:

```powershell
python scripts\marketplace_credential_readonly_e2e.py --platform coupang --confirm-live-readonly
```

스마트스토어만:

```powershell
python scripts\marketplace_credential_readonly_e2e.py --platform smartstore --confirm-live-readonly
```

둘 다:

```powershell
python scripts\marketplace_credential_readonly_e2e.py --platform all --confirm-live-readonly
```

출력에는 성공 여부, 조회 건수, 첫 응답의 field 이름만 포함됩니다. 실제 주문 값은 출력하지 않습니다.

## CI

GitHub Actions에서는 실제 판매자 자격증명을 사용하지 않습니다.
대신 mutation 메서드가 절대 호출되지 않는지, PII/order value가 결과에 노출되지 않는지 fake adapter로 검증합니다.

## 운영 검증

실제 credentialed read-only 검증은 판매자 자격증명이 설정된 로컬/승인된 운영 환경에서 수동 실행합니다. 이 검증 성공 여부는 production readiness 판단의 보조 근거로 사용하며, 자동 mutation E2E로 대체하지 않습니다.
