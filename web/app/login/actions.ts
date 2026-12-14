"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { commerceAuthWrite, commerceWrite, type AuthLoginResult } from "@/lib/api";

export async function loginAction(formData: FormData) {
  const tenantSlug = String(formData.get("tenant_slug") ?? "default").trim() || "default";
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");

  let result: AuthLoginResult;
  try {
    result = await commerceAuthWrite<AuthLoginResult>("/auth/login", {
      tenant_slug: tenantSlug,
      email,
      password,
    });
  } catch (error) {
    const message = error instanceof Error ? error.message : "로그인에 실패했습니다.";
    redirect("/login?error=" + encodeURIComponent(message));
  }

  const store = await cookies();
  store.set("autoseller_session", result.session_token, {
    httpOnly: true,
    sameSite: "lax",
    secure: String(process.env.AUTOSELLER_COOKIE_SECURE ?? "false").toLowerCase() === "true",
    expires: new Date(result.expires_at),
    path: "/",
  });
  redirect("/");
}

export async function logoutAction() {
  try {
    await commerceWrite("/auth/logout", {});
  } catch {
    // Delete the browser session cookie even when the API session is already expired.
  }
  const store = await cookies();
  store.delete("autoseller_session");
  redirect("/login");
}
