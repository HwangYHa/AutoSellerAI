import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { HelpSearch } from "@/components/help-search";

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
  {
    title: "9 · 운영 PC 배포 및 실상품 검증",
    content: "PowerShell에서 기능 브랜치를 내려받고 scripts/operational_rollout.ps1을 실행합니다. 스크립트는 백업·복원 검증, 기존 데이터 보존 배포, 상품 원장 읽기 전용 감사까지 수행합니다. -VerifyLiveSupplierApi는 각 공급처의 기존 연결 상품을 소량 조회합니다. -EnableScheduledSupplierRefresh는 실데이터 검증 게이트 통과 시에만 공급정보 갱신 스케줄을 활성화합니다. 검증 실패나 API 미연동 시 자동 활성화하지 않습니다.",
    links: [["실상품 데이터 검증", "/products/mapping#live-audit"], ["동기화 변경 기록", "/products/mapping#sync-history"], ["작업 결과", "/operations"]],
  },
  {
    title: "10 · 휴대폰 카드형 주문·상품·정산",
    content: "모바일 운영센터에서 최근 주문과 상품을 확인합니다. 주문·상품·정산 원장에서는 좁은 화면에 카드가 표시되어 예외·매칭·가격·재고·손익을 한눈에 볼 수 있습니다. 기존 필터, 상세보기 및 승인이 필요한 작업은 그대로 유지됩니다. 수취인 개인정보는 주문 상세에서만 확인하세요.",
    links: [["모바일 운영센터", "/mobile"], ["모바일 주문", "/orders"], ["모바일 상품", "/products"], ["모바일 정산", "/settlement"]],
  },
  {
    title: "11 · 비공개 HTTPS 외부 접속",
    content: "PC와 휴대폰 모두 Tailscale 로그인, MagicDNS 및 HTTPS 인증서가 필요합니다. 운영 PC의 scripts/configure_private_https.ps1로 Serve만 활성화합니다. 휴대폰 모바일 데이터 환경에서 발급된 https://*.ts.net 주소에 접속하고 별도로 MercantOS Owner 계정으로 로그인해야 합니다. 외부 공개 Funnel이나 포트포워딩은 사용하지 않습니다. tailnet grants로 443 포트 접근자를 제한하세요.",
    links: [["모바일 운영센터", "/mobile"], ["계정·권한", "/account"], ["운영 상태", "/operations"]],
  },
  {
    title: "12 · 자주 발생하는 오류",
    content: "Commerce API 404이면 웹 화면과 Seller API 버전·경로를 확인합니다. 주문이 비어 있으면 퀵수집과 최근 작업 이력·실제 판매채널 인증을 확인합니다. 공급처 원가·배송비·재고·MOQ 미확인은 0이 아니며, 미연결 API가 존재하거나 기존 연결 제품의 원본 상품 식별자가 누락되면 자동 동기화를 활성화하지 않습니다. 로컬 git pull에서 여러 브랜치 오류가 나면 git fetch + git merge --ff-only FETCH_HEAD를 사용하세요. Tailscale이 없다면 먼저 설치해야 합니다. 사용하지 않는 Streamlit 패키지는 scripts/retire_streamlit_local.ps1 -UninstallLocalStreamlit로 선택적으로 제거할 수 있습니다.",
    links: [["API 연결 설정", "/settings/integrations"], ["주문 퀵수집", "/quick-collect"], ["SKU 검토", "/sku-matching"], ["작업 진단", "/operations"]],
  },
  {
    title: "13 · PlayAuto형 운영 콘솔 화면 사용법",
    content: "상단 남색 헤더에서 열린 업무 탭을 확인하고 × 버튼으로 개별 탭을 닫을 수 있습니다. 왼쪽 파란색 레일의 업무 분류를 누르면 하위 메뉴가 열립니다. 주문·상품·재고·정산 페이지는 왼쪽 검색 필터와 오른쪽 운영 원장으로 나뉩니다. 상태별 버튼으로 필터링하고 표의 행을 눌러 상세를 확인하세요. 퀵수집과 SKU 매칭·작업관리는 상단 바로가기에서도 실행할 수 있습니다. 모바일에서는 동일 화면이 카드 방식으로 전환됩니다.",
    links: [["주문 운영", "/orders"], ["상품 원장", "/products"], ["정산 원장", "/settlement"], ["SKU 매칭", "/sku-matching"], ["퀵수집", "/quick-collect"]],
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
      <section className="panel" style={{ marginBottom: 16 }}>
        <h2>지금 바로 실행하는 주요 작업</h2>
        <div className="manualLinks">
          <Link className="primaryButton" href="/quick-collect">주문·공급정보 퀵수집</Link>
          <Link className="ghostButton" href="/sku-matching">SKU 매칭 검토</Link>
          <Link className="ghostButton" href="/mobile">모바일 운영센터</Link>
          <Link className="ghostButton" href="/products/mapping#live-audit">실상품 연결 진단</Link>
        </div>
      </section>
      <HelpSearch chapters={chapters} />
      <section className="panel" style={{ marginTop: 16 }}>
        <h2>운영 PC PowerShell 명령어 (복사해 실행)</h2>
        <p>실행 전에 현재 브랜치와 Docker 상태를 확인하세요. DB 검증 결과가 미정인 상태에서는 자동 발주를 켜지 마세요.</p>
        <pre className="operatorHelpCode"><code>{`cd G:\\Dev\\python-workspace\\AutoSellerAI
git status --short
git switch review/mercantos-supplier-mobile
git fetch origin refs/heads/feature/mercantos-supplier-mobile-foundation
git merge --ff-only FETCH_HEAD
powershell -ExecutionPolicy Bypass -File .\\scripts\\operational_rollout.ps1 -VerifyLiveSupplierApi
# 모든 공급처 실데이터 대조가 정상인 경우에만:
powershell -ExecutionPolicy Bypass -File .\\scripts\\operational_rollout.ps1 -SkipDeploy -EnableScheduledSupplierRefresh
# HTTPS 사설 Serve는 별도 실행:
powershell -ExecutionPolicy Bypass -File .\\scripts\\configure_private_https.ps1`}</code></pre>
        <p className="muted">절대 사용하지 않는 명령: docker compose down -v. PWA는 개인정보·API 응답을 캐시하지 않습니다.</p>
      </section>
    </PageShell>
  );
}
