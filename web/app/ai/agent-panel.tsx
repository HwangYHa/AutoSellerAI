"use client";

import { useActionState } from "react";
import { askOperationsAgent, type AgentState } from "./actions";

const initialState: AgentState = { result: null, error: "" };

function valueText(value: unknown) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "number") return new Intl.NumberFormat("ko-KR").format(value);
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function AgentPanel() {
  const [state, action, pending] = useActionState(askOperationsAgent, initialState);
  const result = state.result;
  const rowKeys = result?.rows?.length ? Object.keys(result.rows[0]).slice(0, 7) : [];

  return (
    <section className="panel agentPanel">
      <div className="panelHead">
        <div>
          <span className="eyebrow">NATURAL LANGUAGE OPS</span>
          <h2>운영 Agent에게 물어보기</h2>
        </div>
        <div className="agentHeadActions">
          {result?.conversation_id ? (
            <span className="muted mono">session {result.conversation_id.slice(0, 8)}</span>
          ) : null}
          <a className="ghostButton" href="/ai">새 대화</a>
        </div>
      </div>

      <form action={action} className="agentForm">
        <input
          name="query"
          required
          placeholder="예: 역마진 상품 보여줘 / 재고 위험 상품 / 가격 변경안 만들어줘"
        />
        <button className="primaryButton" type="submit" disabled={pending}>
          {pending ? "분석 중…" : "질문 실행"}
        </button>
      </form>

      <div className="agentExamples">
        <span>예시</span>
        <code>역마진 상품 보여줘</code>
        <code>재고 위험 상품</code>
        <code>실제 순이익 알려줘</code>
        <code>가격 변경안 만들어줘</code>
        <code>개발 진행률 알려줘</code>
      </div>

      {state.error ? <div className="agentError">{state.error}</div> : null}

      {result ? (
        <div className="agentResult">
          <div className="agentAnswer">
            <span className={result.requires_approval ? "riskPill" : "statePill"}>
              {result.intent}
            </span>
            <strong>{result.answer}</strong>
            <small>근거: {result.grounded_on.join(" · ")}</small>
          </div>

          <div className="plannerMeta">
            <span>Planner <strong>{result.planner.provider}</strong></span>
            <span>신뢰도 <strong>{Math.round(result.planner.confidence * 100)}%</strong></span>
            <span>문맥 <strong>{result.planner.used_context ? "사용" : "미사용"}</strong></span>
            {result.planner.requested_limit ? (
              <span>요청 개수 <strong>{result.planner.requested_limit}</strong></span>
            ) : null}
            {result.planner.fallback_reason ? (
              <span className="dangerText">Fallback: {result.planner.fallback_reason}</span>
            ) : null}
          </div>

          {result.proposals.length ? (
            <div className="agentProposalNotice">
              <strong>승인 필요 Proposal {result.proposals.length}건 생성</strong>
              <span>실제 판매채널 변경은 아직 실행되지 않았습니다.</span>
            </div>
          ) : null}

          {result.rows.length ? (
            <div className="tableWrap agentTable">
              <table>
                <thead>
                  <tr>{rowKeys.map((key) => <th key={key}>{key}</th>)}</tr>
                </thead>
                <tbody>
                  {result.rows.slice(0, 20).map((row, index) => (
                    <tr key={index}>
                      {rowKeys.map((key) => <td key={key}>{valueText(row[key])}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}

          {result.history.length ? (
            <div className="agentHistory">
              <div className="drawerSectionHead">
                <h3>Conversation Context</h3>
                <span>{result.history.length} recent messages</span>
              </div>
              {result.history.map((message, index) => (
                <div className={`agentHistoryRow ${message.role}`} key={index}>
                  <span>{message.role === "user" ? "YOU" : "AI"}</span>
                  <p>{message.content}</p>
                  <small>{message.intent}</small>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
