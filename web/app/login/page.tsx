import { PRODUCT_NAME } from "@/lib/brand";
import { loginAction } from "./actions";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const error = typeof params.error === "string" ? params.error : "";

  return (
    <div className="loginShell">
      <section className="loginCard">
        <div className="brand loginBrand">
          <span className="brandMark">M</span>
          <div>
            <strong>{PRODUCT_NAME}</strong>
            <small>AI Commerce Operations</small>
          </div>
        </div>
        <div>
          <span className="eyebrow">보안 접속</span>
          <h1>로그인</h1>
          <p>테넌트 사용자 계정으로 커머스 운영체제에 접속합니다.</p>
        </div>
        {error ? <div className="errorBanner">{error}</div> : null}
        <form action={loginAction} className="workflowForm">
          <label>테넌트
            <input name="tenant_slug" defaultValue="default" required />
          </label>
          <label>이메일
            <input name="email" type="email" autoComplete="username" required />
          </label>
          <label>비밀번호
            <input name="password" type="password" autoComplete="current-password" required />
          </label>
          <button className="primaryButton" type="submit">로그인</button>
        </form>
        <small className="muted">로컬 개발 모드는 기존 owner fallback을 계속 지원합니다.</small>
      </section>
    </div>
  );
}
