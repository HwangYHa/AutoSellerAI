import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type PlanSnapshot, type UserRow } from "@/lib/api";
import { logoutAction } from "@/app/login/actions";
import { changeTenantUserRole, changeTenantUserStatus, createTenantUser } from "./actions";

export default async function AccountPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const [me, plan, params] = await Promise.all([
    commerceGet<AuthMe>("/auth/me"),
    commerceGet<PlanSnapshot>("/billing/plan"),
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
      eyebrow="SECURITY · ACCOUNT"
      title="계정·권한"
      description="현재 사용자 세션, Tenant, 역할과 접근 권한을 확인합니다."
    >
      <section className="metricGrid">
        <article className="metricCard"><span>Tenant</span><strong>{me.tenant_id}</strong><small>세션 강제 바인딩</small></article>
        <article className="metricCard"><span>Role</span><strong>{me.role}</strong><small>RBAC</small></article>
        <article className="metricCard"><span>User</span><strong>{me.user_id ?? "LOCAL"}</strong><small>{me.email}</small></article>
        <article className="metricCard"><span>Mode</span><strong>{me.local_fallback ? "LOCAL" : "SESSION"}</strong><small>{me.local_fallback ? "개발 fallback" : "인증 세션"}</small></article>
        <article className="metricCard"><span>Plan</span><strong>{plan.label}</strong><small>{plan.plan_code}</small></article>
      </section>

      <section className="panel" style={{marginBottom: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">PLAN · QUOTA</span><h2>사용량 한도</h2></div>
          <span className="statePill">{plan.label}</span>
        </div>
        <div className="costGrid">
          {[
            ["사용자", plan.resources.users],
            ["판매채널 계정", plan.resources.marketplace_accounts],
            ["공급처 계정", plan.resources.supplier_accounts],
            ["Workflow", plan.resources.workflow_rules],
            ["AI Agent / 일", plan.daily_usage.ai_agent_daily],
          ].map(([label, quota]) => {
            const q = quota as {used: number; limit: number | null; remaining: number | null};
            return (
              <div key={String(label)}>
                <span>{String(label)}</span>
                <strong>{q.used} / {q.limit === null ? "∞" : q.limit}</strong>
                <small className="cellSub">남음 {q.remaining === null ? "∞" : q.remaining}</small>
              </div>
            );
          })}
        </div>
      </section>

      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="panel">
        <div className="panelHead">
          <div><span className="eyebrow">SESSION</span><h2>{me.display_name || me.email}</h2></div>
          <form action={logoutAction}><button className="dangerButton" type="submit">로그아웃</button></form>
        </div>
        <p className="muted">production에서는 실제 사용자 세션이 없으면 v4 API 접근이 거부됩니다.</p>
      </section>

      {me.role === "owner" ? (
        <section className="panel" style={{marginTop: 18}}>
          <div className="panelHead">
            <div><span className="eyebrow">USER MANAGEMENT</span><h2>사용자 추가</h2></div>
            <span className="muted">Owner 전용</span>
          </div>
          <form action={createTenantUser} className="workflowForm">
            <div className="formGrid">
              <label>이름<input name="display_name" placeholder="운영 담당자" /></label>
              <label>이메일<input name="email" type="email" required /></label>
              <label>임시 비밀번호<input name="password" type="password" minLength={10} required /></label>
              <label>Role
                <select name="role" defaultValue="viewer">
                  <option value="viewer">viewer</option>
                  <option value="operator">operator</option>
                  <option value="admin">admin</option>
                  <option value="owner">owner</option>
                </select>
              </label>
            </div>
            <button className="primaryButton" type="submit">사용자 생성</button>
          </form>
        </section>
      ) : null}

      {me.role === "owner" ? (
        <section className="panel tablePanel" style={{marginTop: 18}}>
          <div className="panelHead"><h2>Tenant Users</h2><span className="muted">{users.length} users</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>사용자</th><th>이메일</th><th>Role</th><th>상태</th><th>최근 로그인</th><th>관리</th></tr></thead>
              <tbody>
                {users.map((row) => (
                  <tr key={row.id}>
                    <td>{row.display_name || "—"}</td>
                    <td>{row.email}</td>
                    <td><span className="statePill">{row.role}</span></td>
                    <td><span className={row.status === "active" ? "statePill" : "riskPill"}>{row.status}</span></td>
                    <td>{row.last_login_at ? new Date(row.last_login_at).toLocaleString("ko-KR") : "—"}</td>
                    <td>
                      <div className="approvalActions">
                        <form action={changeTenantUserRole}>
                          <input type="hidden" name="user_id" value={row.id} />
                          <select name="role" defaultValue={row.role}>
                            <option value="viewer">viewer</option>
                            <option value="operator">operator</option>
                            <option value="admin">admin</option>
                            <option value="owner">owner</option>
                          </select>
                          <button className="ghostButton" type="submit">Role 저장</button>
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
