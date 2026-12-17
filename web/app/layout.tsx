import type { Metadata } from "next";
import { Sidebar } from "@/components/sidebar";
import { TopWorkbenchBar } from "@/components/top-workbench-bar";
import { PRODUCT_DESCRIPTION, PRODUCT_TITLE } from "@/lib/brand";
import "./globals.css";

export const metadata: Metadata = {
  title: PRODUCT_TITLE,
  description: PRODUCT_DESCRIPTION,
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
