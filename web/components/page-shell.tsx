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
      <header className="pageHeader">
        <div>
          <div className="eyebrow">{eyebrow}</div>
          <h1>{title}</h1>
          <p>{description}</p>
        </div>
        <div className="headerActions">
          <span className="liveBadge"><span className="statusDot" /> LIVE</span>
        </div>
      </header>
      {children}
    </>
  );
}
