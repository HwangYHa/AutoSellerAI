import type { Metadata, Viewport } from "next";
import { Sidebar } from "@/components/sidebar";
import { TopWorkbenchBar } from "@/components/top-workbench-bar";
import { PRODUCT_DESCRIPTION, PRODUCT_TITLE } from "@/lib/brand";
import "./globals.css";
import "./mobile-enhancements.css";
import "./auto-match.css";
import { PwaInstaller } from "@/components/pwa-installer";

export const metadata: Metadata = {
  title: PRODUCT_TITLE,
  description: PRODUCT_DESCRIPTION,
  applicationName: "MercantOS",
  appleWebApp: { capable: true, title: "MercantOS", statusBarStyle: "black-translucent" },
};
export const viewport: Viewport = {
  width: "device-width", initialScale: 1, viewportFit: "cover",
  themeColor: "#0a0d12",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <PwaInstaller />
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
