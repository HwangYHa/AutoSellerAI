"use server";

import { commerceWrite, type AgentQueryResult } from "@/lib/api";

export type AgentState = {
  result: AgentQueryResult | null;
  error: string;
};

export async function askOperationsAgent(
  _previous: AgentState,
  formData: FormData,
): Promise<AgentState> {
  const query = String(formData.get("query") ?? "").trim();
  if (!query) {
    return { result: null, error: "질문을 입력해주세요." };
  }
  try {
    const result = await commerceWrite<AgentQueryResult>("/ai/agent/query", {
      query,
      limit: 20,
      conversation_id: _previous.result?.conversation_id ?? "",
    });
    return { result, error: "" };
  } catch (error) {
    return {
      result: null,
      error: error instanceof Error ? error.message : "AI Agent 요청에 실패했습니다.",
    };
  }
}
