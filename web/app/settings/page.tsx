import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type AutomationBoard, type IntegrationBoard } from "@/lib/api";
import { koRole } from "@/lib/ko-labels";

type SettingRow = { label: string; value: string; note?: string; href?: string };

function SettingSection({ title, rows }: { title: string; rows: SettingRow[] }) {
  return (
    <section className="settingsSection">
      <h2>{title}</h2>
      <div className="settingsRows">
        {rows.map((row) => (
          <details className="settingsRow" key={row.label}>
            <summary>
              <span>{row.label}</span>
              <strong>{row.value}</strong>
              <i>⌄</i>
            </summary>
            <div className="settingsRowBody">
              <p>{row.note || "현재 운영 설정입니다."}</p>
              {row.href ? <Link className="ghostButton" href={row.href}>관련 화면 열기</Link> : null}
            </div>
          </details>
        ))}
      </div>
    </section>
  );
}

export default async function SettingsPage() {
  const [me, automation, integrations] = await Promise.all([
    commerceGet<AuthMe>("/auth/me"),
    commerceGet<AutomationBoard>("/automation"),
    commerceGet<IntegrationBoard>("/integrations"),
  ]);
  const enabledSchedulers = automation.schedulers.filter((x) => x.enabled).length;

  return (
    <PageShell
      eyebrow="시스템 · 환경설정"
      title="환경설정"
      description="주문·재고·상품·자동화·계정 설정을 고밀도 업무형 인터페이스로 모아 확인합니다. 외부 변경은 기존 승인 경계를 유지합니다."
    >
      <div className="settingsTopSummary">
        <div><span>운영 모드</span><strong>개인 전용</strong><small>플랜 제한 없음</small></div>
        <div><span>사용자</span><strong>{me.display_name || me.email}</strong><small>{koRole(me.role)}</small></div>
        <div><span>판매채널</span><strong>{integrations.metrics.marketplaces_configured}/{integrations.metrics.marketplaces}</strong><small>설정 완료</small></div>
        <div><span>공급처</span><strong>{integrations.metrics.suppliers_configured}/{integrations.metrics.suppliers}</strong><small>설정 완료</small></div>
        <div><span>스케줄러</span><strong>{enabledSchedulers}</strong><small>활성 작업</small></div>
      </div>

      <SettingSection title="일반 설정" rows={[
        { label: "리스트 기본 조회 기간", value: "최근 30일", note: "주문·정산·작업 이력은 최근 30일을 기본 범위로 사용합니다." },
        { label: "표시 언어", value: "한국어", note: "운영 UI/상태/큐/작업명을 한국어로 표시합니다." },
        { label: "운영 테마", value: "MercantOS Workbench Light", note: "플레이오토형 밝은 통합 운영 콘솔과 남색 작업 바를 사용합니다. 상품·주문·정산 데이터는 유지됩니다." },
        { label: "개인 전용 권한", value: "무제한", note: "Plan_code 제한 없이 전체 기능을 사용합니다.", href: "/account" },
      ]} />

      <SettingSection title="주문" rows={[
        { label: "주문 수집", value: enabledSchedulers ? "자동화 활성" : "수동", note: "주문 수집 스케줄러와 안전 작업 큐 상태를 확인합니다.", href: "/automation" },
        { label: "주문 동기화", value: "취소·교환·반품 포함", note: "판매채널 상태를 읽어 로컬 주문 상태에 반영합니다.", href: "/orders" },
        { label: "외부 변경 보호", value: "승인 필수", note: "송장·가격·재고 등 외부 변경은 승인 → Outbox → Worker 경계를 통과합니다.", href: "/approvals" },
      ]} />

      <SettingSection title="재고" rows={[
        { label: "안전재고 정책", value: "검증 재고만 사용", note: "공급처 검증값과 신선도 기준을 통과한 재고만 자동화 근거로 사용합니다.", href: "/inventory" },
        { label: "품절·복구 자동화", value: "승인형", note: "다옵션 매핑 근거가 없는 재고 복구는 자동 실행하지 않습니다.", href: "/inventory" },
        { label: "재고 알림", value: "운영 관제 연동", note: "오래된 재고·재고 미확인·실패 작업은 AI 운영과 운영 화면에서 경고합니다.", href: "/ai" },
      ]} />

      <SettingSection title="상품" rows={[
        { label: "상품 등록 기준", value: "통합 상품 원장", note: "공급처 상품을 통합 상품으로 가져온 뒤 판매채널 Listing과 연결합니다.", href: "/products" },
        { label: "상품 SEO 진단", value: "읽기 자동 · 수정 승인", note: "카테고리·상품명·태그·상세정보를 진단하되 라이브 수정은 승인 경계를 유지합니다.", href: "/seo" },
        { label: "공급처 매핑", value: "SKU 기반", note: "동일 상품 자동 매핑은 근거가 있는 SKU/원문/공급처 식별자를 우선합니다.", href: "/products/mapping" },
      ]} />

      <SettingSection title="시스템 설정" rows={[
        { label: "API 연동", value: `${integrations.metrics.marketplaces_configured}개 판매채널 연결`, note: "판매채널·공급처·AI 서비스의 연동 정보를 입력하고 저장합니다.", href: "/settings/integrations#api-settings" },
        { label: "작업 완료 알림", value: "운영 관제", note: "백그라운드 작업·아웃박스·상태전이는 운영 화면에서 추적합니다.", href: "/operations" },
        { label: "사용자·권한", value: koRole(me.role), note: "현재 세션/역할/사용자 상태를 관리합니다.", href: "/account" },
        { label: "사용자 매뉴얼", value: "운영 가이드", note: "공급처 매칭·주문 수집·모바일 접속까지 단계별 안내합니다.", href: "/help" },
        { label: "출시 준비", value: "운영 게이트", note: "프로덕션 준비상태·보안·백업·연동 검증을 확인합니다.", href: "/release" },
      ]} />
    </PageShell>
  );
}