import Link from "next/link";

import { PageShell } from "@/components/page-shell";

const tools = [
  {
    icon: "🔎",
    title: "상품 소싱",
    description: "도매꾹·도매매·온채널·오너클랜 공급상품과 네이버 검색 수요를 함께 비교합니다.",
    href: "/sourcing",
    state: "이관 완료",
  },
  {
    icon: "🚀",
    title: "상품 성장 워크플로우",
    description: "상품 상세자산·Threads 초안·추적 링크·예약 게시·주문 귀속을 캠페인 단위로 연결합니다.",
    href: "/growth",
    state: "이관 완료",
  },
  {
    icon: "🧵",
    title: "소셜커머스 · Threads",
    description: "현황판·콘텐츠·게시물·댓글·구매가능고객·자동화 규칙·귀속매출을 관리합니다.",
    href: "/social",
    state: "이관 완료",
  },
  {
    icon: "🧭",
    title: "통합 판매 운영",
    description: "상품·주문·재고·가격·발주배송·정산 데이터를 Commerce OS 원장으로 이어서 봅니다.",
    href: "/flow",
    state: "이관 완료",
  },
  {
    icon: "🤖",
    title: "AI 캠페인 디렉터",
    description: "상품과 실적 데이터를 읽고 다음 캠페인 액션과 콘텐츠 각도를 계획합니다.",
    href: "/growth",
    state: "성장 허브 통합",
  },
  {
    icon: "💰",
    title: "판매가·마진 최적화",
    description: "공급 원가·수수료·목표마진을 기준으로 가격 변경안을 만들고 승인 후 실행합니다.",
    href: "/pricing",
    state: "이관 완료",
  },
  {
    icon: "📊",
    title: "마켓 SEO 최적화",
    description: "기존 SEO 엔진과 판매채널 상품 동기화 기능을 통합 상품 기준으로 연결하는 영역입니다.",
    href: "/products",
    state: "핵심 데이터 연결",
  },
  {
    icon: "🖼️",
    title: "상품 이미지·상세페이지",
    description: "기존 상품 이미지와 상세 자산을 성장 캠페인의 기준 자산으로 사용합니다.",
    href: "/growth",
    state: "성장 허브 연결",
  },
  {
    icon: "🎨",
    title: "AI 인물 이미지 스튜디오",
    description: "Stable Diffusion 이미지 생성 백엔드는 유지하며 Commerce OS 화면 경계로 통합하는 대상입니다.",
    href: "/operations",
    state: "백엔드 유지",
  },
];

export default function ToolsPage() {
  return (
    <PageShell
      eyebrow="8501 기능 통합 · 성장 도구"
      title="콘텐츠·판매 도구"
      description="기존 Streamlit 도구를 3000 Commerce OS의 상품·캠페인·주문·정산 데이터 흐름에 맞춰 재배치합니다."
    >
      <section className="panel accentPanel">
        <span className="eyebrow">통합 원칙</span>
        <h2>도구마다 데이터를 따로 만들지 않고 같은 상품·캠페인·주문을 사용합니다</h2>
        <div className="pipeline">
          <span>상품 소싱</span><i>→</i><span>통합 상품</span><i>→</i><span>매핑·가격·재고</span>
          <i>→</i><span>상세·콘텐츠</span><i>→</i><span>Threads 캠페인</span>
          <i>→</i><span>클릭·주문</span><i>→</i><span>정산·순이익</span>
        </div>
      </section>

      <section className="legacyToolGrid">
        {tools.map((tool) => (
          <Link className="legacyToolCard" href={tool.href} key={tool.title}>
            <div className="legacyToolIcon">{tool.icon}</div>
            <div>
              <div className="legacyToolHead">
                <h2>{tool.title}</h2>
                <span className="statePill">{tool.state}</span>
              </div>
              <p>{tool.description}</p>
              <strong>화면 열기 →</strong>
            </div>
          </Link>
        ))}
      </section>

      <section className="panel tablePanel">
        <div className="panelHead">
          <div><span className="eyebrow">데이터 관계</span><h2>화면 간 기준키</h2></div>
        </div>
        <div className="tableWrap">
          <table>
            <thead><tr><th>기준 데이터</th><th>연결 화면</th><th>관계</th><th>목적</th></tr></thead>
            <tbody>
              <tr><td><strong>통합 상품 ID / SKU</strong></td><td>소싱·상품·매핑·가격·재고·성장</td><td>1개 상품을 공통 기준으로 사용</td><td>화면마다 상품이 따로 놀지 않도록 통합</td></tr>
              <tr><td><strong>공급처 오퍼</strong></td><td>매핑·가격·재고·발주</td><td>공급가·재고·MOQ·배송비 공유</td><td>가격/재고 판단과 실제 발주 데이터 일치</td></tr>
              <tr><td><strong>campaign_key</strong></td><td>성장·Threads·추적·주문 귀속</td><td>콘텐츠부터 주문까지 동일 캠페인 추적</td><td>어떤 콘텐츠가 매출/순이익을 만들었는지 학습</td></tr>
              <tr><td><strong>주문 품목</strong></td><td>주문·발주배송·정산</td><td>주문→공급처→송장→비용 연결</td><td>실제 주문 단위 순이익 계산</td></tr>
            </tbody>
          </table>
        </div>
      </section>
    </PageShell>
  );
}
