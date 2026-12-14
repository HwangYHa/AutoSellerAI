# SaaS Plans & Quota Enforcement

AutoSellerAI의 `OSTenant.plan_code`는 단순 표시값이 아니라 실제 기능/사용량 제한에 사용됩니다.

현재 플랜:

| Plan | Users | Marketplace accounts | Supplier accounts | Workflow rules | AI Agent/day | Bulk |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Free | 1 | 1 | 1 | 3 | 20 | No |
| Starter | 3 | 2 | 2 | 20 | 200 | Yes |
| Pro | 10 | 5 | 10 | 100 | 2,000 | Yes |
| Owner | Unlimited | Unlimited | Unlimited | Unlimited | Unlimited | Yes |

## 현재 강제되는 경계

- 사용자 생성/비활성 사용자 재활성화
- Workflow rule 신규 생성
- AI Operations Agent 일일 호출량
- Bulk shipment hold/release 기능
- Marketplace/Supplier account quota는 중앙 정책에 포함되어 있으며 account provisioning API가 추가될 때 동일 정책으로 사용합니다.

## API

```http
GET /api/v4/billing/plan
```

응답 예:

```json
{
  "plan_code": "starter",
  "label": "Starter",
  "resources": {
    "users": {"used": 1, "limit": 3, "remaining": 2}
  },
  "daily_usage": {
    "ai_agent_daily": {"used": 15, "limit": 200, "remaining": 185}
  }
}
```

Quota 초과 시:

- 기능 미포함: HTTP 403 / `FEATURE_NOT_INCLUDED`
- 수량/일일 quota 초과: HTTP 429 / `RESOURCE_QUOTA_EXCEEDED` 또는 `DAILY_QUOTA_EXCEEDED`

## Owner plan

기존 단일 운영 Tenant(id=1)는 `owner` plan을 유지하며 모든 quota가 무제한입니다.
따라서 현재 개인 운영 환경에는 새 제한이 적용되지 않습니다.

## 중요

이 계층은 카드결제/구독 청구 시스템이 아닙니다.
실제 결제수단, 구독 갱신, 세금계산서/영수증, Stripe/Toss Payments 등의 청구 기능은 별도 billing provider 단계에서 구현합니다.
