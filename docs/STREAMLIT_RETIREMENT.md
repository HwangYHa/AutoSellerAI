# Streamlit Retirement Plan

AutoSellerAI의 주 운영 UI는 Next.js Commerce Console로 전환한다. Streamlit은 즉시 삭제하지 않고 **legacy/support workspace**로 동결한 뒤 검증된 단계에 따라 퇴역한다.

## 현재 운영 원칙

- 신규 Commerce OS 기능은 Next.js + `/api/v4`에만 추가한다.
- Next.js 페이지는 PostgreSQL ORM/마켓 API를 직접 호출하지 않고 FastAPI 계약만 사용한다.
- Streamlit에는 신규 핵심 운영 기능을 추가하지 않는다.
- 이미지/소셜 등 아직 전용 화면이 필요한 legacy 도구는 독립 기능으로 유지할 수 있지만 Commerce 핵심 원장 쓰기는 v4 API를 통한다.
- 외부 가격·재고·발주·송장 변경은 UI 종류와 무관하게 Approval/Outbox/Worker 안전 경계를 우회할 수 없다.

## Next.js 기능 동등성 Gate

Streamlit Seller OS 제거 전 아래 항목이 Next.js에서 운영 가능해야 한다.

- Overview / 개발 진행률
- 상품 Master + 상세 Drawer
- 주문 + 상세 Drawer / Claim / 실손익
- 발주·배송 + 안전 Bulk Hold/Release
- 재고
- 가격·마진
- 정산·실순이익
- 승인 실행
- Workflow / 실행이력
- 연동 관리
- AI Operations
- Queue / Outbox / Runtime / Observability
- 사용자 계정 / RBAC
- Production Readiness

현재 위 Commerce 핵심 범위는 Next.js에서 제공한다.

## 퇴역 단계

### Phase A — Coexistence

현재 단계.

- Next.js: 주 운영 콘솔 및 기본 Docker Compose UI
- Streamlit: 기존 specialized/legacy 도구 및 긴급 fallback. 기본 실행에서는 비활성화하고 필요할 때만 `--profile legacy-ui`로 기동
- 신규 Commerce 기능은 Next.js에만 구현

### Phase B — Feature Freeze

- Streamlit Commerce 페이지에 신규 기능 개발 금지
- 버그 수정은 데이터 손상/보안/치명 오류만 허용
- 모든 운영 문서와 사용자 진입 링크를 Next.js 기준으로 전환

### Phase C — Stability Window

최소 30일 동안 아래 조건을 만족한다.

- Next.js/FastAPI production blocker 0건
- Critical 데이터 정합성 장애 0건
- PostgreSQL backup/restore drill 지속 성공
- live read-only E2E / load smoke 지속 성공
- Approval/Outbox Dead Letter가 운영 복구 가능
- rollback이 필요한 Next.js 장애가 없음

### Phase D — Streamlit Seller UI Stop

- 배포 전 PostgreSQL 백업 생성 + restore drill 성공
- 마지막 Streamlit 사용 기능 목록 확인
- `autoseller` Streamlit 서비스는 이미 `legacy-ui` opt-in profile로 격리되어 있으므로 외부 진입 링크를 최종 제거
- 필요 시 Docker 서비스는 한 release 동안 disabled fallback으로 보존

### Phase E — Removal

다음 release에서:

- 더 이상 필요한 legacy 기능이 없음을 확인
- rollback tag/commit과 DB backup 보존
- Streamlit Seller UI service 및 사용되지 않는 의존성을 제거
- FastAPI/Next.js production health 검증

## Rollback 원칙

Streamlit 퇴역 과정에서도 데이터 저장소를 되돌리지 않는다.

- PostgreSQL은 계속 source of truth
- 실패 시 애플리케이션 release만 rollback
- `docker compose down -v` 금지
- schema downgrade는 데이터 손실 가능성을 검토하지 않은 채 실행하지 않음

## 완료 판정

Streamlit 코드가 존재하는 것 자체가 전환 실패를 의미하지 않는다. **Commerce 운영의 모든 신규/주요 경로가 Next.js + FastAPI + PostgreSQL을 통하고, Streamlit이 더 이상 핵심 업무에 필요하지 않은 상태**를 기능 전환 완료로 정의한다.
