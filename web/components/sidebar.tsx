import Link from "next/link";

const sections = [
  ["🏠", "Overview", "/"],
  ["🧭", "시작하기", "/onboarding"],
  ["📦", "상품", "/products"],
  ["🛒", "주문", "/orders"],
  ["🚚", "발주·배송", "/fulfillment"],
  ["📊", "재고", "/inventory"],
  ["💰", "가격·마진", "/pricing"],
  ["💳", "정산", "/settlement"],
  ["✅", "승인", "/approvals"],
  ["🤖", "AI", "/ai"],
  ["⚡", "자동화", "/automation"],
  ["🔌", "연동", "/integrations"],
  ["🛠", "운영", "/operations"],
  ["🚀", "출시 준비", "/release"],
  ["👤", "계정", "/account"],
];

export function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brandMark">A</span>
        <div>
          <strong>AutoSellerAI</strong>
          <small>Commerce OS</small>
        </div>
      </div>
      <nav>
        {sections.map(([icon, label, href]) => (
          <Link className="navItem" href={href} key={href}>
            <span>{icon}</span>
            <span>{label}</span>
          </Link>
        ))}
      </nav>
      <div className="sidebarFoot">
        <span className="statusDot" />
        Commerce API v4
      </div>
    </aside>
  );
}
