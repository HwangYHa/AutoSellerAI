import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { commerceGet, type SocialConsoleBoard } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { saveThreadsRule } from "./actions";

const won = new Intl.NumberFormat("ko-KR");

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

export default async function SocialPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const view = textParam(params.view) || "overview";
  const notice = textParam(params.notice);
  const error = textParam(params.error);
  const data = await commerceGet<SocialConsoleBoard>("/social?limit=120");

  const tabs = [
    ["overview", "현황판"],
    ["content", "콘텐츠"],
    ["posts", "게시물"],
    ["comments", "댓글"],
    ["leads", "구매 가능 고객"],
    ["automation", "자동화"],
    ["api", "API 설정"],
  ];
  const hotLeads = data.comments.filter((row) => row.purchase_intent >= 0.7);

  return (
    <PageShell
      eyebrow="소셜커머스 · THREADS"
      title="Threads 판매 운영"
      description="AI 콘텐츠 → 게시/예약 → 댓글 영업 → 추적 링크 → 주문 귀속 → 수익 학습을 상품과 campaign_key 기준으로 연결합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="socialHero panel">
        <div>
          <span className="eyebrow">통합 성장 채널</span>
          <h2>상품·콘텐츠·댓글·매출을 한 흐름으로 관리</h2>
          <p className="muted">8501의 소셜커머스 기능을 3000 운영 콘솔로 옮기고, 성장 허브와 주문·정산 데이터에 연결합니다.</p>
        </div>
        <div className="linkedWorkspaceGrid">
          <Link className="ghostButton" href="/growth">성장 허브</Link>
          <Link className="ghostButton" href="/products">상품센터</Link>
          <Link className="ghostButton" href="/settlement">정산·수익</Link>
          <Link className="ghostButton" href="/sourcing">상품 소싱</Link>
        </div>
      </section>

      <section className="metricGrid">
        <article className="metricCard"><span>게시물</span><strong>{data.metrics.posts}</strong><small>Threads 게시 이력</small></article>
        <article className="metricCard"><span>댓글</span><strong>{data.metrics.comments}</strong><small>수집 댓글</small></article>
        <article className="metricCard"><span>구매 가능 고객</span><strong>{data.metrics.hot_leads}</strong><small>구매의도 70점 이상</small></article>
        <article className="metricCard"><span>추적 클릭</span><strong>{data.metrics.clicks}</strong><small>Tracking Link 클릭</small></article>
        <article className="metricCard"><span>귀속 매출</span><strong>₩{won.format(data.metrics.attributed_revenue)}</strong><small>캠페인 귀속 주문</small></article>
      </section>

      <nav className="socialTabs">
        {tabs.map(([key, label]) => (
          <Link key={key} className={view === key ? "statusTab statusTabActive" : "statusTab"} href={"/social?view=" + key}>
            {label}
          </Link>
        ))}
      </nav>

      {view === "overview" ? (
        <section className="twoCol">
          <article className="panel">
            <span className="eyebrow">판매 퍼널</span>
            <h2>콘텐츠 → 클릭 → 주문 → 매출</h2>
            <div className="sourceInsightGrid">
              <div><span>콘텐츠 초안</span><strong>{data.metrics.drafts}</strong></div>
              <div><span>예약 대기</span><strong>{data.metrics.scheduled}</strong></div>
              <div><span>추적 링크</span><strong>{data.metrics.tracking_links}</strong></div>
              <div><span>귀속 주문</span><strong>{data.metrics.attributed_orders}</strong></div>
            </div>
            <div className="pipeline">
              <span>통합 상품</span><i>→</i><span>AI 콘텐츠</span><i>→</i><span>게시/예약</span><i>→</i><span>댓글</span><i>→</i><span>추적 클릭</span><i>→</i><span>주문</span><i>→</i><span>정산 손익</span>
            </div>
          </article>
          <article className="panel">
            <span className="eyebrow">Threads 연결</span>
            <h2>{data.credential.connected ? "계정 연결됨" : "계정 미연결"}</h2>
            <div className="sourceInsightGrid">
              <div><span>사용자</span><strong>{data.credential.username || "—"}</strong></div>
              <div><span>상태</span><strong>{koStatus(data.credential.status || (data.credential.connected ? "active" : "not_configured"))}</strong></div>
              <div><span>남은 일수</span><strong>{data.credential.days_remaining ?? "—"}</strong></div>
              <div><span>귀속 신뢰도</span><strong>{(data.metrics.avg_confidence * 100).toFixed(1)}%</strong></div>
            </div>
            <p className="muted">OAuth 토큰 원문은 화면에 노출하지 않습니다. 외부 게시/답글 실행은 승인·명시 실행 경계를 유지합니다.</p>
          </article>
        </section>
      ) : null}

      {view === "content" ? (
        <section className="panel tablePanel">
          <div className="panelHead">
            <div><span className="eyebrow">AI 콘텐츠</span><h2>최근 생성 초안</h2></div>
            <Link className="primaryButton" href="/growth">새 캠페인에서 생성</Link>
          </div>
          <div className="tableWrap"><table>
            <thead><tr><th>상품</th><th>각도</th><th>본문</th><th>CTA</th><th>AI 점수</th><th>상태</th></tr></thead>
            <tbody>
              {data.drafts.map((row) => <tr key={row.id}><td><strong>{row.product_name || "상품 #" + row.product_id}</strong></td><td>{row.angle}</td><td className="socialTextCell">{row.body}</td><td>{row.cta_keyword || "—"}</td><td>{row.score.toFixed(0)}</td><td>{koStatus(row.status)}</td></tr>)}
              {!data.drafts.length ? <tr><td colSpan={6} className="emptyCell">생성된 콘텐츠 초안이 없습니다.</td></tr> : null}
            </tbody>
          </table></div>
        </section>
      ) : null}

      {view === "posts" ? (
        <section className="twoCol">
          <article className="panel tablePanel">
            <div className="panelHead"><div><span className="eyebrow">게시 이력</span><h2>Threads 게시물</h2></div></div>
            <div className="tableWrap"><table>
              <thead><tr><th>상품/캠페인</th><th>내용</th><th>상태</th><th>게시 시각</th></tr></thead>
              <tbody>{data.posts.map((row) => <tr key={row.id}><td><strong>{row.product_name || "미연결"}</strong><small className="cellSub">{row.campaign_key || "캠페인 없음"}</small></td><td className="socialTextCell">{row.content}</td><td>{koStatus(row.status)}</td><td>{new Date(row.published_at).toLocaleString("ko-KR")}</td></tr>)}</tbody>
            </table></div>
          </article>
          <article className="panel tablePanel">
            <div className="panelHead"><div><span className="eyebrow">예약 현황</span><h2>예약 게시</h2></div></div>
            <div className="tableWrap"><table>
              <thead><tr><th>상품</th><th>캠페인</th><th>상태</th><th>예약 시각</th></tr></thead>
              <tbody>{data.schedules.map((row) => <tr key={row.id}><td>{row.product_name || "상품 #" + row.product_id}</td><td>{row.campaign_key || "—"}</td><td>{koStatus(row.status)}</td><td>{new Date(row.scheduled_at).toLocaleString("ko-KR")}</td></tr>)}</tbody>
            </table></div>
          </article>
        </section>
      ) : null}

      {view === "comments" ? (
        <section className="panel tablePanel">
          <div className="panelHead"><div><span className="eyebrow">댓글 관리</span><h2>수집 댓글과 구매의도</h2></div><span className="muted">사람 확인 필요 {data.metrics.human_required}건</span></div>
          <div className="tableWrap"><table>
            <thead><tr><th>사용자</th><th>댓글</th><th>의도</th><th>구매의도</th><th>사람 확인</th><th>수집 시각</th></tr></thead>
            <tbody>{data.comments.map((row) => <tr key={row.id}><td>{row.username || "—"}</td><td className="socialTextCell">{row.text}</td><td>{row.intent}</td><td><strong>{Math.round(row.purchase_intent * 100)}</strong></td><td>{row.requires_human ? "필요" : "자동 처리 가능"}</td><td>{new Date(row.received_at).toLocaleString("ko-KR")}</td></tr>)}</tbody>
          </table></div>
        </section>
      ) : null}

      {view === "leads" ? (
        <section className="panel tablePanel">
          <div className="panelHead"><div><span className="eyebrow">구매 가능 고객</span><h2>구매의도 70점 이상</h2></div><span className="muted">{hotLeads.length}명</span></div>
          <div className="tableWrap"><table>
            <thead><tr><th>사용자</th><th>댓글</th><th>의도</th><th>구매의도</th><th>사람 확인</th></tr></thead>
            <tbody>{hotLeads.map((row) => <tr key={row.id}><td><strong>{row.username || "—"}</strong></td><td className="socialTextCell">{row.text}</td><td>{row.intent}</td><td>{Math.round(row.purchase_intent * 100)}</td><td>{row.requires_human ? "필요" : "불필요"}</td></tr>)}</tbody>
          </table></div>
        </section>
      ) : null}

      {view === "automation" ? (
        <section className="twoCol">
          <article className="panel">
            <span className="eyebrow">자동화 규칙</span>
            <h2>댓글 키워드 → 답글 템플릿</h2>
            <form className="workflowForm" action={saveThreadsRule}>
              <label><span>감지 키워드</span><input name="keyword" required placeholder="예: 구매, 가격, 링크" /></label>
              <label><span>답글 템플릿</span><textarea name="reply_template" required rows={5} placeholder="문의 주셔서 감사합니다. 상세 링크를 확인해주세요." /></label>
              <label><span>우선순위</span><input name="priority" type="number" defaultValue={100} min={0} /></label>
              <input type="hidden" name="enabled" value="1" />
              <button className="primaryButton" type="submit">규칙 저장</button>
            </form>
          </article>
          <article className="panel tablePanel">
            <div className="panelHead"><div><span className="eyebrow">규칙 목록</span><h2>현재 자동화 규칙</h2></div></div>
            <div className="tableWrap"><table>
              <thead><tr><th>키워드</th><th>답글</th><th>우선순위</th><th>상태</th></tr></thead>
              <tbody>{data.rules.map((row) => <tr key={row.id}><td><strong>{row.keyword}</strong></td><td className="socialTextCell">{row.reply_template}</td><td>{row.priority}</td><td>{row.enabled ? "활성" : "비활성"}</td></tr>)}</tbody>
            </table></div>
          </article>
        </section>
      ) : null}

      {view === "api" ? (
        <section className="panel">
          <span className="eyebrow">API 설정</span>
          <h2>Meta Threads 연동 상태</h2>
          <div className="sourceInsightGrid">
            <div><span>OAuth 연결</span><strong>{data.credential.connected ? "연결됨" : "미연결"}</strong></div>
            <div><span>사용자</span><strong>{data.credential.username || "—"}</strong></div>
            <div><span>토큰 상태</span><strong>{koStatus(data.credential.status || "not_configured")}</strong></div>
            <div><span>토큰 잔여</span><strong>{data.credential.days_remaining == null ? "—" : String(data.credential.days_remaining) + "일"}</strong></div>
          </div>
          <div className="noticeBanner">접근 토큰은 암호화 저장하며 화면에 원문을 노출하지 않습니다. OAuth 연결/재연결은 연동 설정에서 관리하도록 통합할 예정입니다.</div>
        </section>
      ) : null}

      <section className="panel tablePanel">
        <div className="panelHead"><div><span className="eyebrow">수익 귀속</span><h2>캠페인 → 주문 연결 이력</h2></div><Link className="ghostButton" href="/settlement">정산·수익으로 이동</Link></div>
        <div className="tableWrap"><table>
          <thead><tr><th>판매채널 주문</th><th>상품</th><th>캠페인</th><th>귀속 방식</th><th>신뢰도</th><th>매출</th></tr></thead>
          <tbody>{data.attributions.map((row) => <tr key={row.id}><td>{row.platform} · {row.platform_order_id}</td><td>{row.product_name || "상품 #" + row.product_id}</td><td>{row.campaign_key || "—"}</td><td>{row.type}</td><td>{(row.confidence * 100).toFixed(0)}%</td><td>₩{won.format(row.order_amount)}</td></tr>)}</tbody>
        </table></div>
      </section>
    </PageShell>
  );
}
