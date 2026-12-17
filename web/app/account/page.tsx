import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type UserRow } from "@/lib/api";
import { koRole, koStatus } from "@/lib/ko-labels";
import { logoutAction } from "@/app/login/actions";
import { changeTenantUserRole, changeTenantUserStatus, createTenantUser } from "./actions";

export default async function AccountPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [me, params] = await Promise.all([
    commerceGet<AuthMe>("/auth/me"),
    searchParams,
  ]);
  const notice = typeof params.notice === "string" ? params.notice : "";
  const error = typeof params.error === "string" ? params.error : "";
  let users: UserRow[] = [];
  if (me.role === "owner") {
    const response = await commerceGet<{items: UserRow[]; count: number}>("/users");
    users = response.items;
  }

  return (
    <PageShell
      eyebrow="보안 설정 · 계정 관리"
      title="계정·권한"
      description="현재 사용자 세션, 테넌트, 역할과 접근 권한을 확인합니다."
    >
      <nav className="accountTabs" aria-label="계정 관리 탭">
        <a href="#my-info">내 정보 관리</a>
        <a href="#company-info">회사 정보 관리</a>
        <a href="#user-management">사용자 관리</a>
      </nav>

      <section className="metricGrid" id="my-info">
        <article className="metricCard"><span>테넌트</span><strong>{me.tenant_id}</strong><small>세션 강제 바인딩</small></article>
        <article className="metricCard"><span>역할</span><strong>{koRole(me.role)}</strong><small>역할 기반 접근 제어</small></article>
        <article className="metricCard"><span>사용자</span><strong>{me.user_id ?? "로컬"}</strong><small>{me.email}</small></article>
        <article className="metricCard"><span>세션 모드</span><strong>{me.local_fallback ? "로컬" : "세션"}</strong><small>{me.local_fallback ? "개발 대체 모드" : "인증 세션"}</small></article>
        <article className="metricCard"><span>접근 권한</span><strong>무제한</strong><small>소유자 전체 기능 모드</small></article>
      </section>

      <section className="panel accountInfoPanel" id="company-info" style={{marginBottom: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">회사 정보 관리</span><h2>개인 판매자 운영 프로필</h2></div>
          <span className="statePill">개인 전용</span>
        </div>
        <div className="settingsRows">
          <div className="settingsRow accountStaticRow"><div>운영 주체</div><strong>{me.display_name || "소유자"}</strong><span>현재 로그인 계정 기준</span></div>
          <div className="settingsRow accountStaticRow"><div>판매채널</div><strong>쿠팡 · 네이버 스마트스토어</strong><span>연동 화면에서 자격증명 상태 관리</span></div>
          <div className="settingsRow accountStaticRow"><div>사용 모드</div><strong>개인 전용 MercantOS</strong><span>Plan_code 제한 없음</span></div>
        </div>
      </section>

      <section className="panel" style={{marginBottom: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">단일 소유자 모드</span><h2>모든 기능 무제한</h2></div>
          <span className="statePill">무제한</span>
        </div>
        <p className="muted">
          MercantOS는 개인 전용 AI 커머스 운영 모드입니다. AI 에이전트, 워크플로우, 대량 작업,
          판매채널/공급처 연동에 플랜 또는 일일 사용량 제한을 적용하지 않습니다.
        </p>
      </section>

      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="panel">
        <div className="panelHead">
          <div><span className="eyebrow">세션</span><h2>{me.display_name || me.email}</h2></div>
          <form action={logoutAction}><button className="dangerButton" type="submit">로그아웃</button></form>
        </div>
        <p className="muted">운영 환경에서는 실제 사용자 세션이 없으면 v4 API 접근이 거부됩니다.</p>
      </section>

      {me.role === "owner" ? (
        <section className="panel" id="user-management" style={{marginTop: 18}}>
          <div className="panelHead">
            <div><span className="eyebrow">사용자 관리</span><h2>사용자 추가</h2></div>
            <span className="muted">소유자 전용</span>
          </div>
          <form action={createTenantUser} className="workflowForm">
            <div className="formGrid">
              <label>이름<input name="display_name" placeholder="운영 담당자" /></label>
              <label>이메일<input name="email" type="email" required /></label>
              <label>임시 비밀번호<input name="password" type="password" minLength={10} required /></label>
              <label>역할
                <select name="role" defaultValue="viewer">
                  <option value="viewer">조회 전용</option>
                  <option value="operator">운영자</option>
                  <option value="admin">관리자</option>
                  <option value="owner">소유자</option>
                </select>
              </label>
            </div>
            <button className="primaryButton" type="submit">사용자 생성</button>
          </form>
        </section>
      ) : null}

      {me.role === "owner" ? (
        <section className="panel tablePanel" style={{marginTop: 18}}>
          <div className="panelHead"><h2>테넌트 사용자 목록</h2><span className="muted">총 {users.length}명</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>사용자</th><th>이메일</th><th>역할</th><th>상태</th><th>최근 로그인</th><th>관리</th></tr></thead>
              <tbody>
                {users.map((row) => (
                  <tr key={row.id}>
                    <td>{row.display_name || "—"}</td>
                    <td>{row.email}</td>
                    <td><span className="statePill">{koRole(row.role)}</span></td>
                    <td><span className={row.status === "active" ? "statePill" : "riskPill"}>{koStatus(row.status)}</span></td>
                    <td>{row.last_login_at ? new Date(row.last_login_at).toLocaleString("ko-KR") : "—"}</td>
                    <td>
                      <div className="approvalActions">
                        <form action={changeTenantUserRole}>
                          <input type="hidden" name="user_id" value={row.id} />
                          <select name="role" defaultValue={row.role}>
                            <option value="viewer">조회 전용</option>
                            <option value="operator">운영자</option>
                            <option value="admin">관리자</option>
                            <option value="owner">소유자</option>
                          </select>
                          <button className="ghostButton" type="submit">역할 저장</button>
                        </form>
                        {row.id !== me.user_id ? (
                          <form action={changeTenantUserStatus}>
                            <input type="hidden" name="user_id" value={row.id} />
                            <input type="hidden" name="status" value={row.status === "active" ? "disabled" : "active"} />
                            <button className={row.status === "active" ? "dangerButton" : "ghostButton"} type="submit">
                              {row.status === "active" ? "비활성화" : "활성화"}
                            </button>
                          </form>
                        ) : <span className="muted">현재 사용자</span>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </PageShell>
  );
}
