import type { ReactNode } from "react";

export function PageShell({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <>
      <header className="pageHeader workbenchPageHeader">
        <div>
          <div className="pageMetaLine"><span className="eyebrow">{eyebrow}</span><span className="pageModeBadge">운영 화면</span></div>
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
        <div className="headerActions">
          <span className="liveBadge"><span className="statusDot" /> 실시간</span><span className="headerHint">PostgreSQL · Redis · Queue</span>
        </div>
      </header>
      {children}
    </>
  );
}
