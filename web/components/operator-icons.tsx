import type { SVGProps, ReactNode } from "react";

export type OperatorIconName =
  | "home" | "orders" | "question" | "inventory" | "products" | "chart"
  | "settlement" | "tasks" | "logs" | "settings" | "mobile" | "search"
  | "help" | "bell" | "calendar" | "plus" | "sync" | "user"
  | "menu" | "close" | "arrow" | "check" | "link";

const paths: Record<OperatorIconName, ReactNode> = {
  home: <><path d="m3 10 9-7 9 7v10H3z" /><path d="M9 20v-7h6v7" /></>,
  orders: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" /></>,
  question: <><path d="M6 8h12M6 12h8"/><path d="M4 4h16v14H9l-5 3z"/></>,
  inventory: <><path d="m3 7 9-4 9 4v11l-9 4-9-4z"/><path d="m3 7 9 5 9-5M12 12v10"/></>,
  products: <><path d="M3 3h9l9 9-9 9-9-9z"/><circle cx="8" cy="8" r="1"/></>,
  chart: <><path d="M4 20V4M4 20h17M8 17v-5M13 17V8M18 17V5"/></>,
  settlement: <><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18M7 15h4"/></>,
  tasks: <><rect x="3" y="4" width="18" height="17" rx="2"/><path d="m7 10 2 2 4-4M15 11h3M7 17h11"/></>,
  logs: <><path d="M5 4h14v16H5zM8 8h8M8 12h8M8 16h5"/></>,
  settings: <><circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2.2 2.2M16.8 16.8 19 19M19 5l-2.2 2.2M7.2 16.8 5 19"/></>,
  mobile: <><rect x="6" y="2" width="12" height="20" rx="2"/><path d="M10 18h4"/></>,
  search: <><circle cx="10.7" cy="10.7" r="6.6"/><path d="m16 16 5 5"/></>,
  help: <><circle cx="12" cy="12" r="9"/><path d="M9.4 9.5a2.8 2.8 0 1 1 4.8 2.1c-1.4 1.1-2.2 1.4-2.2 3"/><path d="M12 18h.01"/></>,
  bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4M17 3v4M3 10h18"/></>,
  plus: <path d="M12 4v16M4 12h16"/>,
  sync: <><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5 9A8 8 0 0 1 19 7M19 15A8 8 0 0 1 5 17"/></>,
  user: <><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/></>,
  menu: <path d="M3 6h18M3 12h18M3 18h18"/>,
  close: <path d="M5 5 19 19M19 5 5 19"/>,
  arrow: <path d="m9 5 7 7-7 7"/>,
  check: <path d="m4 12 5 5L20 6"/>,
  link: <><path d="M10 14a5 5 0 0 0 7-7l-2-2a5 5 0 0 0-7 0"/><path d="M14 10a5 5 0 0 0-7 7l2 2a5 5 0 0 0 7 0"/></>,
};

export function OperatorIcon({ name, size = 18, ...rest }: {
  name: OperatorIconName; size?: number
} & Omit<SVGProps<SVGSVGElement>, "name">) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width={size} height={size}
    fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
    strokeLinejoin="round" focusable="false" {...rest}>{paths[name]}</svg>;
}
