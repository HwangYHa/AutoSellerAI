import type { Metadata } from "next";
import { Sidebar } from "@/components/sidebar";
import { TopWorkbenchBar } from "@/components/top-workbench-bar";
import "./globals.css";

export const metadata: Metadata = {
  title: "MercantOS — AI Commerce Operations",
  description: "AI 기반 멀티채널 커머스 운영·자동화 시스템",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <div className="appFrame">
          <Sidebar />
          <div className="workbenchFrame">
            <TopWorkbenchBar />
            <main className="mainArea">{children}</main>
          </div>
        </div>
      </body>
    </html>
  );
}
