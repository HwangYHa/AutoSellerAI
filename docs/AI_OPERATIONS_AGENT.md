# AI Operations Agent

AutoSellerAI의 Operations Agent는 **LLM이 직접 운영 명령을 실행하지 않는 구조**입니다.

## 실행 구조

```text
User Query
   ↓
Planner
   ↓
검증된 Intent
   ↓
Canonical Commerce Read Model / Deterministic Executor
   ↓
조회 결과 또는 Action Proposal
   ↓
Approval
   ↓
Outbox / Worker
   ↓
Marketplace / Supplier
```

Planner는 SQL, Marketplace API, 발주 payload를 만들 수 없습니다. 허용된 intent 중 하나를 선택하는 역할만 합니다.

## 기본 Privacy Mode

기본 설정:

```dotenv
OPERATIONS_AGENT_PLANNER_PROVIDER=deterministic
```

이 상태에서는 Operations Agent 질문을 외부 LLM으로 전송하지 않습니다.

지원 설정:

- `deterministic`: 로컬 규칙 기반 planner. 기본값.
- `auto`: Claude API key가 있으면 Claude planner, 없으면 deterministic.
- `claude`: Claude planner 요청. 오류/잘못된 intent는 deterministic으로 자동 fallback.

Claude planner를 사용하는 경우 최근 대화와 현재 질문의 제한된 텍스트가 intent 분류를 위해 provider에 전달될 수 있습니다.

## 허용 Intent

- roadmap
- negative_margin
- below_target_margin
- price_proposal
- inventory_risk
- profit
- failed_jobs
- pending_approvals
- outbox_attention
- overview

이 목록 밖의 LLM 출력은 실행하지 않습니다.

## Multi-turn Context

첫 질문은 새 `conversation_id`를 생성합니다.

예:

```text
사용자: 역마진 상품 보여줘
Agent: 역마진 Listing 8건...

사용자: 그중 5개만 보여줘
Planner: 이전 negative_margin intent 유지, limit=5

사용자: 가격 변경안 만들어줘
Planner: price_proposal
Agent: approval_required Proposal 생성
```

대화는 Tenant와 사용자에 묶입니다. 다른 Tenant/사용자가 같은 conversation ID를 재사용할 수 없습니다.

DB에는 다음만 보존합니다.

- 사용자 질문(최대 4,000자)
- Agent 답변 요약
- intent / planner provider
- row count
- Proposal ID
- grounding label

**전체 결과 row 원문은 대화 기록에 복제 저장하지 않습니다.**

## Action Safety

`price_proposal` 같은 action intent도 외부 가격을 바로 변경하지 않습니다.

```text
Planner
 → deterministic candidate calculation
 → os_ai_action_proposals
 → approval_required
 → 사용자 승인
 → Outbox
 → Worker
 → Marketplace Adapter
```

Viewer는 조회 대화만 가능하고, Action Proposal 생성에는 operator 이상 권한이 필요합니다.

## 운영 확인

AI 화면:

```text
http://localhost:3000/ai
```

표시 항목:

- conversation session
- planner provider
- confidence
- context 사용 여부
- requested limit
- fallback reason
- recent conversation

환경변수:

```dotenv
OPERATIONS_AGENT_PLANNER_PROVIDER=deterministic
OPERATIONS_AGENT_HISTORY_MESSAGES=8
```
