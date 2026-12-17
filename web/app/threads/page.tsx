import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { socialGet, type ThreadsAttribution, type ThreadsComment, type ThreadsLead, type ThreadsOauthStatus, type ThreadsSchedule } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { connectThreads, createThreadsRule, refreshThreadsToken, runThreadsAttribution } from "./actions";

const won = new Intl.NumberFormat("ko-KR");
function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

export default async function ThreadsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const notice = textParam(params.notice);
  const error = textParam(params.error);
  const results = await Promise.allSettled([
    socialGet<ThreadsOauthStatus>("/api/v1/threads/oauth/status"),
    socialGet<ThreadsComment[]>("/api/v1/threads/comments?limit=50"),
    socialGet<ThreadsLead[]>("/api/v1/threads/leads?min_score=0.7&limit=50"),
    socialGet<ThreadsSchedule[]>("/api/v1/threads/schedules?limit=100"),
    socialGet<ThreadsAttribution>("/api/v1/attribution?limit=200"),
  ]);
  const oauth: ThreadsOauthStatus = results[0].status === "fulfilled" ? results[0].value : { connected: false, error: String(results[0].reason || "") };
  const comments = results[1].status === "fulfilled" ? results[1].value : [];
  const leads = results[2].status === "fulfilled" ? results[2].value : [];
  const schedules = results[3].status === "fulfilled" ? results[3].value : [];
  const attribution = results[4].status === "fulfilled" ? results[4].value : { summary: {}, items: [] };
  const socialError = results.find((x) => x.status === "rejected");
  const summary = attribution.summary;
  const scheduled = schedules.filter((x) => ["pending", "scheduled", "queued"].includes(String(x.status))).length;
  const published = schedules.filter((x) => ["published", "succeeded", "completed"].includes(String(x.status))).length;

  return (
    <PageShell
      eyebrow="소셜커머스 · Threads"
      title="Threads 운영센터"
      description="콘텐츠 초안·예약 게시·댓글 영업·구매 가능 고객·추적 링크·주문 귀속을 상품 성장 데이터와 연결합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}
      {socialError ? <div className="errorBanner">Social API 연결을 확인하세요. 일부 데이터가 비어 있을 수 있습니다.</div> : null}

      <section className="metricGrid">
        <article className="metricCard"><span>Threads 계정</span><strong>{oauth.connected ? "연결됨" : "미연결"}</strong><small>{String(oauth.username || oauth.error || "OAuth 상태")}</small></article>
        <article className="metricCard"><span>댓글</span><strong>{comments.length}</strong><small>최근 수집 기준</small></article>
        <article className="metricCard"><span>구매 가능 고객</span><strong>{leads.length}</strong><small>구매의도 70% 이상</small></article>
        <article className="metricCard"><span>예약 대기</span><strong>{scheduled}</strong><small>스케줄러 대기</small></article>
        <article className="metricCard"><span>게시 완료</span><strong>{published}</strong><small>예약 이력 기준</small></article>
        <article className="metricCard"><span>귀속 주문</span><strong>{Number(summary.attributed_orders ?? 0)}</strong><small>귀속 매출 ₩{won.format(Number(summary.attributed_revenue ?? 0))}</small></article>
      </section>

      <section className="twoCol">
        <article className="panel">
          <div className="panelHead"><div><span className="eyebrow">계정·API</span><h2>Meta Threads 연결</h2></div><span className={oauth.connected ? "statePill" : "riskPill"}>{oauth.connected ? "연결됨" : "미연결"}</span></div>
          {oauth.connected ? (
            <>
              <p><strong>{String(oauth.username || "Threads 계정")}</strong></p>
              <p className="muted">만료: {oauth.expires_at ? new Date(String(oauth.expires_at)).toLocaleString("ko-KR") : "확인 불가"} · 남은 일수 {String(oauth.days_remaining ?? "—")}</p>
              <form action={refreshThreadsToken}><button className="ghostButton" type="submit">토큰 갱신</button></form>
            </>
          ) : (
            <>
              <p className="muted">8501의 API 설정 화면과 동일한 OAuth 계정을 사용합니다. 토큰 원문은 화면에 노출하지 않습니다.</p>
              <form action={connectThreads}><button className="primaryButton" type="submit">Threads 계정 연결</button></form>
            </>
          )}
        </article>

        <article className="panel">
          <div className="panelHead"><div><span className="eyebrow">콘텐츠 흐름</span><h2>상품 → 콘텐츠 → 게시 → 주문 귀속</h2></div><Link className="ghostButton" href="/growth">성장 허브</Link></div>
          <div className="pipeline"><span>통합 상품</span><i>→</i><span>AI 초안</span><i>→</i><span>이미지</span><i>→</i><span>예약 게시</span><i>→</i><span>댓글/클릭</span><i>→</i><span>귀속 주문</span></div>
          <div className="rowActionLinks"><Link href="/growth">콘텐츠·캠페인 만들기</Link><Link href="/image-studio">AI 이미지 생성</Link><Link href="/settlement">실순이익 확인</Link></div>
        </article>
      </section>

      <section className="twoCol">
        <article className="panel">
          <span className="eyebrow">댓글 자동화</span>
          <h2>키워드 자동 답글 규칙</h2>
          <form className="workflowForm" action={createThreadsRule}>
            <label><span>감지 키워드</span><input name="keyword" required maxLength={100} placeholder="예: 가격, 링크, 구매" /></label>
            <label><span>답글 템플릿</span><textarea name="reply_template" required maxLength={450} placeholder="예: 확인 가능한 구매 링크를 안내드릴게요." /></label>
            <label><span>우선순위</span><input name="priority" type="number" defaultValue="100" /></label>
            <button className="primaryButton" type="submit">자동화 규칙 저장</button>
          </form>
        </article>
        <article className="panel">
          <span className="eyebrow">수익 인텔리전스</span>
          <h2>추적 주문 귀속</h2>
          <div className="sourceInsightGrid">
            <div><span>분석 주문</span><strong>{won.format(Number(summary.orders ?? 0))}</strong></div>
            <div><span>귀속 주문</span><strong>{won.format(Number(summary.attributed_orders ?? 0))}</strong></div>
            <div><span>귀속 매출</span><strong>₩{won.format(Number(summary.attributed_revenue ?? 0))}</strong></div>
            <div><span>평균 신뢰도</span><strong>{(Number(summary.avg_confidence ?? 0) * 100).toFixed(1)}%</strong></div>
          </div>
          <form action={runThreadsAttribution}><button className="ghostButton" type="submit">최근 72시간 귀속 재계산</button></form>
        </article>
      </section>

      <section className="twoCol">
        <article className="panel tablePanel">
          <div className="panelHead"><div><span className="eyebrow">구매 가능 고객</span><h2>구매의도 70% 이상</h2></div><span className="muted">{leads.length}건</span></div>
          <div className="tableWrap"><table><thead><tr><th>사용자</th><th>댓글</th><th>의도</th><th>점수</th><th>사람 확인</th></tr></thead><tbody>
            {leads.map((row) => <tr key={row.id}><td>{row.username || "—"}</td><td>{row.text}</td><td>{row.intent || "—"}</td><td>{(row.purchase_intent * 100).toFixed(0)}%</td><td>{row.requires_human ? "필요" : "자동 처리 가능"}</td></tr>)}
            {!leads.length ? <tr><td className="emptyCell" colSpan={5}>현재 조건에 맞는 구매 가능 고객이 없습니다.</td></tr> : null}
          </tbody></table></div>
        </article>
        <article className="panel tablePanel">
          <div className="panelHead"><div><span className="eyebrow">AI 답글함</span><h2>최근 댓글</h2></div><span className="muted">{comments.length}건</span></div>
          <div className="tableWrap"><table><thead><tr><th>사용자</th><th>댓글</th><th>의도</th><th>구매의도</th><th>상태</th></tr></thead><tbody>
            {comments.map((row) => <tr key={row.id}><td>{row.username || "—"}</td><td>{row.text}</td><td>{row.intent || "—"}</td><td>{(row.purchase_intent * 100).toFixed(0)}%</td><td>{row.requires_human ? "사람 확인" : row.processed ? "처리됨" : "대기"}</td></tr>)}
            {!comments.length ? <tr><td className="emptyCell" colSpan={5}>수집된 댓글이 없습니다.</td></tr> : null}
          </tbody></table></div>
        </article>
      </section>

      <section className="panel tablePanel">
        <div className="panelHead"><div><span className="eyebrow">게시·예약</span><h2>Threads 게시 일정</h2></div><span className="muted">{schedules.length}건</span></div>
        <div className="tableWrap"><table><thead><tr><th>예약 시각</th><th>상품</th><th>캠페인</th><th>내용</th><th>미디어</th><th>상태</th><th>오류</th></tr></thead><tbody>
          {schedules.map((row) => <tr key={row.id}><td>{new Date(row.scheduled_at_utc).toLocaleString("ko-KR")}</td><td><Link href={`/growth?product_id=${row.product_id}`}>상품 #{row.product_id}</Link></td><td className="mono">{row.campaign_key || "—"}</td><td>{row.content.slice(0, 100)}</td><td>{row.media_type}</td><td><span className="statePill">{koStatus(row.status)}</span></td><td className="dangerText">{row.error || "—"}</td></tr>)}
          {!schedules.length ? <tr><td className="emptyCell" colSpan={7}>예약 게시 이력이 없습니다.</td></tr> : null}
        </tbody></table></div>
      </section>
    </PageShell>
  );
}