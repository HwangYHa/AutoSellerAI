"use client";

import { useEffect } from "react";

export function PwaInstaller() {
  useEffect(() => {
    if (!("serviceWorker" in navigator)) return;
    if (location.protocol !== "https:" && !["localhost", "127.0.0.1"].includes(location.hostname)) return;
    navigator.serviceWorker.register("/sw.js").catch(() => {
      // Browser compatibility / private-mode failures do not block normal use.
    });
  }, []);
  return null;
}
