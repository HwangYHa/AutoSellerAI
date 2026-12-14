import { PageShell } from "@/components/page-shell";
import { commerceGet, type AuthMe, type UserRow } from "@/lib/api";
import { logoutAction } from "@/app/login/actions";

export default async function AccountPage() {
  const me = await commerceGet<AuthMe>("/auth/me");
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
      </section>

      <section className="panel">
        <div className="panelHead">
          <div><span className="eyebrow">SESSION</span><h2>{me.display_name || me.email}</h2></div>
          <form action={logoutAction}><button className="dangerButton" type="submit">로그아웃</button></form>
        </div>
        <p className="muted">production에서는 실제 사용자 세션이 없으면 v4 API 접근이 거부됩니다.</p>
      </section>

      {me.role === "owner" ? (
        <section className="panel tablePanel" style={{marginTop: 18}}>
          <div className="panelHead"><h2>Tenant Users</h2><span className="muted">{users.length} users</span></div>
          <div className="tableWrap">
            <table>
              <thead><tr><th>사용자</th><th>이메일</th><th>Role</th><th>상태</th><th>최근 로그인</th></tr></thead>
              <tbody>
                {users.map((row) => (
                  <tr key={row.id}>
                    <td>{row.display_name || "—"}</td>
                    <td>{row.email}</td>
                    <td><span className="statePill">{row.role}</span></td>
                    <td>{row.status}</td>
                    <td>{row.last_login_at ? new Date(row.last_login_at).toLocaleString("ko-KR") : "—"}</td>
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
