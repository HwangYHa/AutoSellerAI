import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type AuthMe,
  type AutomationBoard,
  type IntegrationBoard,
  type PlanSnapshot,
  type ReleaseReadiness,
  type RuntimeHealth,
} from "@/lib/api";

type Step = {
  key: string;
  title: string;
  detail: string;
  done: boolean;
  required: boolean;
  href: string;
};

export default async function OnboardingPage() {
  const [me, plan, integrations, runtime, automation, readiness] = await Promise.all([
    commerceGet<AuthMe>("/auth/me"),
    commerceGet<PlanSnapshot>("/billing/plan"),
    commerceGet<IntegrationBoard>("/integrations"),
    commerceGet<RuntimeHealth>("/operations/runtime"),
    commerceGet<AutomationBoard>("/automation"),
    commerceGet<ReleaseReadiness>("/operations/release-readiness?strict=false"),
  ]);

  const steps: Step[] = [
    {
      key: "account",
      title: "계정·Tenant 확인",
      detail: `${me.email} · ${me.role} · Tenant ${me.tenant_id}`,
      done: true,
      required: true,
      href: "/account",
    },
    {
      key: "plan",
      title: "SaaS Plan 확인",
      detail: `${plan.label} · 사용자 ${plan.resources.users.used}/${plan.resources.users.limit ?? "∞"}`,
      done: true,
      required: true,
      href: "/account",
    },
    {
      key: "marketplace",
      title: "판매채널 연동",
      detail: `${integrations.metrics.marketplaces_configured}/${integrations.metrics.marketplaces} configured`,
      done: integrations.metrics.marketplaces_configured > 0,
      required: true,
      href: "/integrations",
    },
    {
      key: "supplier",
      title: "공급처 연동",
      detail: `${integrations.metrics.suppliers_configured}/${integrations.metrics.suppliers} configured`,
      done: integrations.metrics.suppliers_configured > 0,
      required: true,
      href: "/integrations",
    },
    {
      key: "runtime",
      title: "Runtime 준비",
      detail: `${runtime.status} · PostgreSQL ${runtime.database.status} · workers ${runtime.rq.worker_count}`,
      done: runtime.ready,
      required: true,
      href: "/operations",
    },
    {
      key: "workflow",
      title: "Workflow 자동화",
      detail: `${automation.metrics.workflow_rules} rules · ${automation.metrics.enabled_rules} enabled`,
      done: automation.metrics.workflow_rules > 0,
      required: false,
      href: "/automation",
    },
    {
      key: "release",
      title: "출시 준비 점검",
      detail: `${readiness.summary.blockers} blockers · ${readiness.summary.warnings} warnings`,
      done: readiness.summary.blockers === 0,
      required: false,
      href: "/release",
    },
  ];

  const required = steps.filter((step) => step.required);
  const completed = required.filter((step) => step.done).length;
  const percent = Math.round((completed / required.length) * 100);

  return (
    <PageShell
      eyebrow="GETTING STARTED"
      title="시작하기"
      description="계정부터 판매채널·공급처·Runtime·자동화·출시 준비까지 현재 설정 상태를 순서대로 확인합니다."
    >
      <section className="panel onboardingHero">
        <div>
          <span className="eyebrow">TENANT ONBOARDING</span>
          <h2>{completed}/{required.length} 필수 단계 완료</h2>
          <p className="muted">필수 설정 완료율 {percent}% · 선택 단계는 운영 방식에 따라 추가하면 됩니다.</p>
        </div>
        <strong className="roadmapPercent">{percent}%</strong>
      </section>

      <div className="progressTrack" style={{marginTop: 14, marginBottom: 18}}>
        <div className="progressFill" style={{width: `${percent}%`}} />
      </div>

      <section className="onboardingGrid">
        {steps.map((step, index) => (
          <a className="onboardingStep" href={step.href} key={step.key}>
            <div className="onboardingStepNo">{index + 1}</div>
            <div>
              <div className="onboardingStepTitle">
                <strong>{step.title}</strong>
                <span className={step.done ? "statePill" : "riskPill"}>
                  {step.done ? "완료" : step.required ? "필수" : "선택"}
                </span>
              </div>
              <p>{step.detail}</p>
            </div>
          </a>
        ))}
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">SAFE VALIDATION</span><h2>운영 전 검증 명령</h2></div>
          <span className="muted">실판매 mutation 없음</span>
        </div>
        <div className="onboardingCommands">
          <div>
            <strong>Runtime / 전체 API</strong>
            <pre className="commandBox">python scripts/e2e_readonly_smoke.py --base-url http://127.0.0.1:8001</pre>
          </div>
          <div>
            <strong>판매채널 자격증명 Read-only</strong>
            <pre className="commandBox">python scripts/marketplace_credential_readonly_e2e.py --platform all --confirm-live-readonly</pre>
          </div>
          <div>
            <strong>Production readiness</strong>
            <pre className="commandBox">python scripts/production_readiness.py --strict --json</pre>
          </div>
        </div>
      </section>

      <section className="panel" style={{marginTop: 18}}>
        <div className="panelHead">
          <div><span className="eyebrow">LOCAL UPDATE</span><h2>안전한 업데이트</h2></div>
        </div>
        <pre className="commandBox">{`cd G:\\Dev\\python-workspace\\AutoSellerAI
git pull origin main
docker compose down
docker compose up -d --build`}</pre>
        <p className="muted">데이터 volume을 보존하기 위해 일반 업데이트에서는 <code>docker compose down -v</code>를 사용하지 않습니다.</p>
      </section>
    </PageShell>
  );
}
