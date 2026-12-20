import Link from "next/link";

import { PageShell } from "@/components/page-shell";

const chapters = [
  {
    title: "1 · 첫 실행 및 연동",
    content: "연동에서 쿠팡·스마트스토어와 5개 공급처 API 설정을 저장하고 연결 상태를 확인하세요. 공급처별 지원 기능은 API가 제공한 범위로 제한됩니다.",
    links: [["API 연결 설정", "/settings/integrations"], ["환경설정", "/settings"], ["상태 점검", "/operations"]],
  },
  {
    title: "2 · 주문 자동 수집과 수동 동기화",
    content: "주문센터에서 최근 7일·30일 기간을 선택해 주문 동기화를 실행하세요. 자동 수집은 작업 스케줄러로 운용하며, 실패한 주문은 작업 로그에서 원인을 확인합니다. 누락 주문을 위해 주문번호 수동 입력은 필요하지 않습니다.",
    links: [["퀵수집", "/quick-collect"], ["주문센터", "/orders"], ["작업관리", "/operations"], ["스케줄러", "/automation"]],
  },
  {
    title: "3 · 통합 상품과 공급처 자동 매칭",
    content: "매핑센터에서 '미연결 상품 자동 탐색'을 실행하세요. 먼저 미리보기로 동일 상품 판정·배송비 포함 최저가·MOQ 1개·재고 검증을 확인합니다. '검증된 상품만 자동 연결'은 확실한 후보만 공급처에 연결합니다. 이름 유사도만으로는 절대 연결되지 않으며 나머지는 검토 대상입니다.",
    links: [["SKU 매칭", "/sku-matching"], ["상품 매핑센터", "/products/mapping"], ["통합 상품", "/products"], ["소싱", "/sourcing"]],
  },
  {
    title: "4 · 공급정보 동기화 및 자동 발주 보호",
    content: "연동 메뉴에서 연결 공급처 갱신을 실행합니다. 정기 공급정보 갱신은 워크플로우의 supplier_offer_sync 작업에서 확인하세요. 재고 미확인과 재고 0개는 다르며, 상품 매칭 성공만으로 자동 발주가 승인되지 않습니다.",
    links: [["공급정보 변경 이력", "/products/mapping#sync-history"], ["퀵수집", "/quick-collect"], ["재고 관리", "/inventory"], ["승인 작업함", "/approvals"]],
  },
  {
    title: "5 · 실데이터 검증·공급처 API 샘플 확인",
    content: "매핑센터의 실데이터 검증에서는 연결된 상품 수, 실공급처 중복, 공급가·배송비·재고·MOQ 미검증 항목을 읽기 전용으로 확인할 수 있습니다. 운영 PC에서 python scripts/verify_supplier_live_data.py를 실행하면 집계 결과가 출력됩니다. --remote-sample 옵션은 명시적으로 실행할 때만 각 공급처에 소량의 원본 상품 조회를 보냅니다. 오매칭은 SKU 매칭 상세에서 수동 검토하고 자동 발주는 하지 않습니다.",
    links: [["실데이터 검증", "/products/mapping#live-audit"], ["SKU 매칭", "/sku-matching"]],
  },
  {
    title: "6 · 상품, 재고, 가격, 정산",
    content: "상품센터에서 판매상태와 옵션을 확인하고 재고·가격·정산 메뉴로 이동합니다. 판매채널 변경 및 발주는 승인 절차가 필요합니다. 예상 이익과 실제 확정 이익은 분리해서 확인하세요.",
    links: [["상품", "/products"], ["재고", "/inventory"], ["가격", "/pricing"], ["정산", "/settlement"]],
  },
  {
    title: "7 · 모바일 설치 및 외부 HTTPS",
    content: "스마트폰과 PC에 Tailscale 앱을 설치하고 같은 계정의 사설 네트워크로 로그인하세요. PC에서 관리자 PowerShell로 scripts/configure_private_https.ps1을 실행하면 MercantOS를 사설 HTTPS로 노출할 수 있습니다. Tailscale Funnel과 공유기 포트 포워딩은 사용하지 마세요. 스마트폰 브라우저의 '홈 화면에 추가'로 앱처럼 열 수 있습니다.",
    links: [["계정", "/account"], ["운영 상태", "/operations"]],
  },
  {
    title: "8 · 장애 대응·백업",
    content: "주문이 보이지 않으면 주문 동기화 작업 상태와 API 인증부터 확인하세요. PostgreSQL 변경 전에는 백업을 생성하고 복원 테스트를 수행합니다. docker compose down -v 명령은 사용하지 않습니다. data/ 로컬 폴더는 Git 초기화·정리 대상이 아닙니다.",
    links: [["로그", "/operations"], ["출시 준비 점검", "/release"]],
  },
] as const;

export default function HelpPage() {
  return (
    <PageShell eyebrow="도움말 · 운영 가이드" title="MercantOS 사용자 매뉴얼"
      description="초기 연동부터 주문 수집, 공급처 매칭, 정산, 모바일 운영까지. 실제 업무 순서에 따라 정리했습니다.">
      <section className="panel" style={{ marginBottom: 16 }}>
        <h2>빠른 시작</h2>
        <p className="muted">연동 확인 → 주문 동기화 → 공급처 매칭 미리보기 → 검토/연결 → 공급정보 갱신 → 정산 확인</p>
        <p className="muted">모든 기능은 기존 승인·검증 게이트를 따릅니다. 연결 가능 상태와 실제 자동발주 가능 상태는 다를 수 있습니다.</p>
      </section>
      <div className="manualGrid">
        {chapters.map((chapter) => (
          <section className="panel manualChapter" key={chapter.title}>
            <h2>{chapter.title}</h2>
            <p>{chapter.content}</p>
            <div className="manualLinks">
              {chapter.links.map(([label, href]) => <Link key={href} href={href} className="ghostButton">{label}</Link>)}
            </div>
          </section>
        ))}
      </div>
    </PageShell>
  );
}
