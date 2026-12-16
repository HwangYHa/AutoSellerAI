"use client";

import { useMemo, useState } from "react";

import type { AutomationBoard, WorkflowCatalog } from "@/lib/api";
import { createWorkflowRule, setWorkflowEnabled } from "./actions";

type ConditionDraft = {
  id: number;
  field: string;
  op: string;
  value: string;
};

type BindingDraft = {
  mode: "fact" | "constant";
  value: string;
};

type ActionDraft = {
  id: number;
  kind: "proposal" | "task";
  code: string;
  title: string;
  riskLevel: string;
  bindings: Record<string, BindingDraft>;
  params: Record<string, string>;
};

let draftId = 1;
const nextId = () => draftId++;

const UNARY_OPS = new Set(["truthy", "falsy", "is_null", "not_null"]);

function scalar(value: string, type: string) {
  if (type === "number") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : value;
  }
  if (type === "boolean") return value === "true";
  return value;
}

function conditionValue(
  row: ConditionDraft,
  factType: string,
): string | number | boolean | Array<string | number | boolean> | undefined {
  if (UNARY_OPS.has(row.op)) return undefined;
  if (row.op === "in" || row.op === "not_in") {
    return row.value
      .split(",")
      .map((value) => value.trim())
      .filter(Boolean)
      .map((value) => scalar(value, factType));
  }
  return scalar(row.value.trim(), factType);
}

function constantValue(value: string, type: string) {
  return scalar(value.trim(), type);
}

function displayValue(value: unknown) {
  if (Array.isArray(value)) return value.join(", ");
  if (value === null || value === undefined) return "";
  return String(value);
}

export function WorkflowVisualBuilder({
  data,
  catalog,
}: {
  data: AutomationBoard;
  catalog: WorkflowCatalog;
}) {
  const firstTrigger = catalog.triggers[0];
  const [ruleId, setRuleId] = useState(0);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [triggerType, setTriggerType] = useState(
    firstTrigger?.event_type ?? "",
  );
  const [riskMode, setRiskMode] = useState<
    "suggest" | "approval" | "auto_safe"
  >("approval");
  const [priority, setPriority] = useState("100");
  const [enabled, setEnabled] = useState(true);
  const [conditions, setConditions] = useState<ConditionDraft[]>([]);
  const [actions, setActions] = useState<ActionDraft[]>([]);

  const trigger = useMemo(
    () => catalog.triggers.find((row) => row.event_type === triggerType),
    [catalog.triggers, triggerType],
  );
  const facts = trigger?.facts ?? [];
  const factByField = useMemo(
    () => Object.fromEntries(facts.map((row) => [row.field, row])),
    [facts],
  );

  function reset() {
    setRuleId(0);
    setName("");
    setDescription("");
    setTriggerType(firstTrigger?.event_type ?? "");
    setRiskMode("approval");
    setPriority("100");
    setEnabled(true);
    setConditions([]);
    setActions([]);
  }

  function makeProposal(actionType?: string): ActionDraft {
    const spec =
      catalog.proposal_actions.find(
        (row) => row.action_type === actionType,
      ) ?? catalog.proposal_actions[0];
    const bindings: Record<string, BindingDraft> = {};
    for (const field of spec?.payload_fields ?? []) {
      const matchingFact = facts.find((fact) => fact.field === field.name);
      bindings[field.name] = matchingFact
        ? { mode: "fact", value: matchingFact.field }
        : { mode: "constant", value: "" };
    }
    return {
      id: nextId(),
      kind: "proposal",
      code: spec?.action_type ?? "",
      title: spec?.label ?? "",
      riskLevel: spec?.risk_level ?? "high",
      bindings,
      params: {},
    };
  }

  function makeTask(taskType?: string): ActionDraft {
    const spec =
      catalog.safe_tasks.find((row) => row.task_type === taskType) ??
      catalog.safe_tasks[0];
    const params: Record<string, string> = {};
    for (const param of spec?.params ?? []) {
      params[param.name] = String(param.default ?? "");
    }
    return {
      id: nextId(),
      kind: "task",
      code: spec?.task_type ?? "",
      title: spec?.label ?? "",
      riskLevel: "low",
      bindings: {},
      params,
    };
  }

  function addCondition() {
    setConditions((current) => [
      ...current,
      {
        id: nextId(),
        field: facts[0]?.field ?? "",
        op: "eq",
        value: "",
      },
    ]);
  }

  function addProposal() {
    setActions((current) => [...current, makeProposal()]);
  }

  function addTask() {
    setRiskMode("auto_safe");
    setActions((current) => [...current, makeTask()]);
  }

  function changeProposalType(id: number, code: string) {
    const spec = catalog.proposal_actions.find(
      (row) => row.action_type === code,
    );
    setActions((current) =>
      current.map((row) => {
        if (row.id !== id || !spec) return row;
        const bindings: Record<string, BindingDraft> = {};
        for (const field of spec.payload_fields) {
          const old = row.bindings[field.name];
          const matchingFact = facts.find(
            (fact) => fact.field === field.name,
          );
          bindings[field.name] =
            old ??
            (matchingFact
              ? { mode: "fact", value: matchingFact.field }
              : { mode: "constant", value: "" });
        }
        return {
          ...row,
          code,
          title: spec.label,
          riskLevel: spec.risk_level,
          bindings,
        };
      }),
    );
  }

  function changeTaskType(id: number, code: string) {
    const spec = catalog.safe_tasks.find((row) => row.task_type === code);
    setActions((current) =>
      current.map((row) => {
        if (row.id !== id || !spec) return row;
        const params: Record<string, string> = {};
        for (const param of spec.params) {
          params[param.name] = String(param.default ?? "");
        }
        return { ...row, code, title: spec.label, params };
      }),
    );
  }

  function loadRule(rule: AutomationBoard["rules"][number]) {
    setRuleId(rule.id);
    setName(rule.name);
    setDescription(rule.description);
    setTriggerType(rule.trigger_type);
    setRiskMode(
      rule.risk_mode === "suggest" ||
        rule.risk_mode === "approval" ||
        rule.risk_mode === "auto_safe"
        ? rule.risk_mode
        : "approval",
    );
    setPriority(String(rule.priority));
    setEnabled(rule.enabled);
    setConditions(
      rule.conditions.map((condition) => ({
        id: nextId(),
        field: String(condition.field ?? ""),
        op: String(condition.op ?? "eq"),
        value: displayValue(condition.value),
      })),
    );
    setActions(
      rule.actions.map((action) => {
        const kind =
          String(action.type ?? "proposal") === "task"
            ? "task"
            : "proposal";
        if (kind === "task") {
          const code = String(action.task_type ?? "");
          const payload =
            action.payload && typeof action.payload === "object"
              ? (action.payload as Record<string, unknown>)
              : {};
          return {
            id: nextId(),
            kind,
            code,
            title:
              catalog.safe_tasks.find((row) => row.task_type === code)
                ?.label ?? code,
            riskLevel: "low",
            bindings: {},
            params: Object.fromEntries(
              Object.entries(payload).map(([key, value]) => [
                key,
                displayValue(value),
              ]),
            ),
          };
        }

        const code = String(action.action_type ?? "");
        const payload =
          action.payload && typeof action.payload === "object"
            ? (action.payload as Record<string, unknown>)
            : {};
        const bindings: Record<string, BindingDraft> = {};
        for (const [key, value] of Object.entries(payload)) {
          const text = displayValue(value);
          bindings[key] = text.startsWith("$fact.")
            ? { mode: "fact", value: text.slice(6) }
            : { mode: "constant", value: text };
        }
        return {
          id: nextId(),
          kind,
          code,
          title: String(
            action.title ??
              catalog.proposal_actions.find(
                (row) => row.action_type === code,
              )?.label ??
              code,
          ),
          riskLevel: String(action.risk_level ?? "high"),
          bindings,
          params: {},
        };
      }),
    );
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const serializedConditions = useMemo(
    () =>
      conditions.map((row) => {
        const type = factByField[row.field]?.type ?? "string";
        const value = conditionValue(row, type);
        return value === undefined
          ? { field: row.field, op: row.op }
          : { field: row.field, op: row.op, value };
      }),
    [conditions, factByField],
  );

  const serializedActions = useMemo(
    () =>
      actions.map((row) => {
        if (row.kind === "task") {
          const spec = catalog.safe_tasks.find(
            (task) => task.task_type === row.code,
          );
          const payload: Record<string, unknown> = {};
          for (const param of spec?.params ?? []) {
            const raw = row.params[param.name] ?? "";
            if (raw === "") continue;
            payload[param.name] = constantValue(raw, param.type);
          }
          return {
            type: "task",
            task_type: row.code,
            payload,
          };
        }

        const spec = catalog.proposal_actions.find(
          (action) => action.action_type === row.code,
        );
        const payload: Record<string, unknown> = {};
        for (const field of spec?.payload_fields ?? []) {
          const binding = row.bindings[field.name];
          if (!binding || !binding.value.trim()) continue;
          payload[field.name] =
            binding.mode === "fact"
              ? "$fact." + binding.value
              : constantValue(binding.value, field.type);
        }
        return {
          type: "proposal",
          action_type: row.code,
          title: row.title || spec?.label || row.code,
          risk_level: row.riskLevel || spec?.risk_level || "high",
          payload,
        };
      }),
    [actions, catalog],
  );

  const builderIssues = useMemo(() => {
    const issues: string[] = [];
    if (!name.trim()) issues.push("Workflow 이름이 필요합니다.");
    if (!triggerType) issues.push("WHEN Trigger를 선택해주세요.");

    for (const row of conditions) {
      const fact = factByField[row.field];
      if (!fact) {
        issues.push("Trigger에 없는 IF field가 있습니다.");
        continue;
      }
      if (!row.op) issues.push("IF operator가 필요합니다.");
      if (!UNARY_OPS.has(row.op) && !row.value.trim()) {
        issues.push(fact.label + " 조건의 비교값이 필요합니다.");
      }
      if (
        fact.type === "number" &&
        !UNARY_OPS.has(row.op) &&
        row.op !== "in" &&
        row.op !== "not_in" &&
        !Number.isFinite(Number(row.value))
      ) {
        issues.push(fact.label + " 비교값은 숫자여야 합니다.");
      }
    }

    for (const row of actions) {
      if (!row.code) {
        issues.push("THEN 액션을 선택해주세요.");
        continue;
      }
      if (row.kind === "task" && riskMode !== "auto_safe") {
        issues.push("안전 Task 자동실행은 Risk Mode를 auto_safe로 설정해야 합니다.");
      }
      if (row.kind === "proposal") {
        const spec = catalog.proposal_actions.find(
          (action) => action.action_type === row.code,
        );
        for (const field of spec?.payload_fields ?? []) {
          if (!field.required) continue;
          const binding = row.bindings[field.name];
          if (!binding?.value.trim()) {
            issues.push(spec!.label + "의 " + field.label + " 값이 필요합니다.");
          }
          if (
            binding?.mode === "fact" &&
            !facts.some((fact) => fact.field === binding.value)
          ) {
            issues.push(
              spec!.label +
                "의 " +
                field.label +
                " fact binding이 현재 Trigger에 없습니다.",
            );
          }
        }
      }
    }
    return Array.from(new Set(issues));
  }, [
    name,
    triggerType,
    conditions,
    actions,
    riskMode,
    factByField,
    facts,
    catalog.proposal_actions,
  ]);

  return (
    <>
      <section className="panel workflowBuilder">
        <div className="panelHead">
          <div>
            <span className="eyebrow">VISUAL WORKFLOW BUILDER</span>
            <h2>{ruleId ? "Workflow 편집" : "새 Workflow 만들기"}</h2>
          </div>
          <div className="workflowBuilderHeadActions">
            {ruleId ? (
              <span className="statePill">Rule #{ruleId}</span>
            ) : (
              <span className="statePill">NEW</span>
            )}
            <button className="ghostButton" type="button" onClick={reset}>
              새로 만들기
            </button>
          </div>
        </div>

        <form action={createWorkflowRule} className="workflowVisualForm">
          <input type="hidden" name="rule_id" value={ruleId || ""} />
          <input type="hidden" name="enabled" value={enabled ? "true" : "false"} />
          <input
            type="hidden"
            name="conditions"
            value={JSON.stringify(serializedConditions)}
          />
          <input
            type="hidden"
            name="actions"
            value={JSON.stringify(serializedActions)}
          />

          <div className="workflowMetaGrid">
            <label>
              <span>Workflow 이름</span>
              <input
                name="name"
                required
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder="예: 저재고 감지 후 재고 자동화 평가"
              />
            </label>
            <label>
              <span>Priority</span>
              <input
                name="priority"
                type="number"
                min="0"
                max="10000"
                value={priority}
                onChange={(event) => setPriority(event.target.value)}
              />
            </label>
            <label>
              <span>Risk Mode</span>
              <select
                name="risk_mode"
                value={riskMode}
                onChange={(event) =>
                  setRiskMode(
                    event.target.value as
                      | "suggest"
                      | "approval"
                      | "auto_safe",
                  )
                }
              >
                {catalog.risk_modes.map((row) => (
                  <option key={row.value} value={row.value}>
                    {row.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="workflowEnabledToggle">
              <span>상태</span>
              <button
                type="button"
                className={enabled ? "statePill" : "riskPill"}
                onClick={() => setEnabled((value) => !value)}
              >
                {enabled ? "ENABLED" : "DISABLED"}
              </button>
            </label>
          </div>

          <label className="workflowDescription">
            <span>설명</span>
            <input
              name="description"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="운영자가 이 규칙의 목적을 바로 이해할 수 있게 작성"
            />
          </label>

          <div className="workflowCanvas">
            <article className="workflowNode whenNode">
              <div className="workflowNodeNo">1</div>
              <div>
                <span className="eyebrow">WHEN · EVENT</span>
                <h3>무슨 일이 발생하면?</h3>
                <select
                  name="trigger_type"
                  value={triggerType}
                  onChange={(event) => {
                    setTriggerType(event.target.value);
                    setConditions([]);
                    setActions([]);
                  }}
                >
                  {catalog.triggers.map((row) => (
                    <option key={row.event_type} value={row.event_type}>
                      [{row.group}] {row.label}
                    </option>
                  ))}
                </select>
                <strong className="workflowCode">{triggerType}</strong>
                <p>{trigger?.description ?? ""}</p>
                <div className="workflowFactChips">
                  {facts.map((fact) => (
                    <span key={fact.field}>
                      {fact.label}
                      <small>{fact.field}</small>
                    </span>
                  ))}
                </div>
              </div>
            </article>

            <div className="workflowConnector">→</div>

            <article className="workflowNode ifNode">
              <div className="workflowNodeNo">2</div>
              <div>
                <span className="eyebrow">IF · CONDITIONS</span>
                <h3>어떤 조건일 때?</h3>
                <div className="workflowConditionList">
                  {conditions.map((row, index) => {
                    const fact = factByField[row.field];
                    const operators = catalog.condition_operators.filter(
                      (op) =>
                        !fact ||
                        op.types.includes(fact.type) ||
                        ["is_null", "not_null"].includes(op.value),
                    );
                    return (
                      <div className="workflowConditionRow" key={row.id}>
                        <span className="workflowAnd">
                          {index === 0 ? "IF" : "AND"}
                        </span>
                        <select
                          value={row.field}
                          onChange={(event) =>
                            setConditions((current) =>
                              current.map((item) =>
                                item.id === row.id
                                  ? { ...item, field: event.target.value }
                                  : item,
                              ),
                            )
                          }
                        >
                          {facts.map((item) => (
                            <option key={item.field} value={item.field}>
                              {item.label}
                            </option>
                          ))}
                        </select>
                        <select
                          value={row.op}
                          onChange={(event) =>
                            setConditions((current) =>
                              current.map((item) =>
                                item.id === row.id
                                  ? { ...item, op: event.target.value }
                                  : item,
                              ),
                            )
                          }
                        >
                          {operators.map((op) => (
                            <option key={op.value} value={op.value}>
                              {op.label}
                            </option>
                          ))}
                        </select>
                        {!UNARY_OPS.has(row.op) ? (
                          fact?.type === "boolean" ? (
                            <select
                              value={row.value}
                              onChange={(event) =>
                                setConditions((current) =>
                                  current.map((item) =>
                                    item.id === row.id
                                      ? { ...item, value: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                            >
                              <option value="">선택</option>
                              <option value="true">true</option>
                              <option value="false">false</option>
                            </select>
                          ) : (
                            <input
                              value={row.value}
                              onChange={(event) =>
                                setConditions((current) =>
                                  current.map((item) =>
                                    item.id === row.id
                                      ? { ...item, value: event.target.value }
                                      : item,
                                  ),
                                )
                              }
                              placeholder={
                                row.op === "in" || row.op === "not_in"
                                  ? "쉼표로 여러 값"
                                  : fact?.type === "number"
                                    ? "숫자"
                                    : "비교값"
                              }
                            />
                          )
                        ) : (
                          <span className="workflowUnary">값 입력 없음</span>
                        )}
                        <button
                          className="workflowRemove"
                          type="button"
                          onClick={() =>
                            setConditions((current) =>
                              current.filter((item) => item.id !== row.id),
                            )
                          }
                        >
                          ×
                        </button>
                      </div>
                    );
                  })}
                  {!conditions.length ? (
                    <p className="workflowEmptyHint">
                      조건이 없으면 Trigger 발생 시 항상 실행됩니다.
                    </p>
                  ) : null}
                </div>
                <button
                  className="ghostButton"
                  type="button"
                  onClick={addCondition}
                  disabled={!facts.length}
                >
                  + 조건 추가
                </button>
              </div>
            </article>

            <div className="workflowConnector">→</div>

            <article className="workflowNode thenNode">
              <div className="workflowNodeNo">3</div>
              <div>
                <span className="eyebrow">THEN · ACTIONS</span>
                <h3>무엇을 할까?</h3>
                <div className="workflowActionList">
                  {actions.map((row, index) => {
                    const proposalSpec =
                      row.kind === "proposal"
                        ? catalog.proposal_actions.find(
                            (item) => item.action_type === row.code,
                          )
                        : undefined;
                    const taskSpec =
                      row.kind === "task"
                        ? catalog.safe_tasks.find(
                            (item) => item.task_type === row.code,
                          )
                        : undefined;
                    return (
                      <div className="workflowActionCard" key={row.id}>
                        <div className="workflowActionHead">
                          <span>Action {index + 1}</span>
                          <button
                            className="workflowRemove"
                            type="button"
                            onClick={() =>
                              setActions((current) =>
                                current.filter((item) => item.id !== row.id),
                              )
                            }
                          >
                            ×
                          </button>
                        </div>
                        <div className="workflowActionKind">
                          <button
                            type="button"
                            className={
                              row.kind === "proposal"
                                ? "statusTab statusTabActive"
                                : "statusTab"
                            }
                            onClick={() =>
                              setActions((current) =>
                                current.map((item) =>
                                  item.id === row.id
                                    ? makeProposal(item.code)
                                    : item,
                                ),
                              )
                            }
                          >
                            승인 Proposal
                          </button>
                          <button
                            type="button"
                            className={
                              row.kind === "task"
                                ? "statusTab statusTabActive"
                                : "statusTab"
                            }
                            onClick={() => {
                              setRiskMode("auto_safe");
                              setActions((current) =>
                                current.map((item) =>
                                  item.id === row.id
                                    ? makeTask()
                                    : item,
                                ),
                              );
                            }}
                          >
                            안전 Task
                          </button>
                        </div>

                        {row.kind === "proposal" ? (
                          <>
                            <select
                              value={row.code}
                              onChange={(event) =>
                                changeProposalType(
                                  row.id,
                                  event.target.value,
                                )
                              }
                            >
                              {catalog.proposal_actions.map((item) => (
                                <option
                                  key={item.action_type}
                                  value={item.action_type}
                                >
                                  {item.label}
                                </option>
                              ))}
                            </select>
                            <p>{proposalSpec?.description}</p>
                            <label className="workflowActionTitle">
                              <span>승인 제목</span>
                              <input
                                value={row.title}
                                onChange={(event) =>
                                  setActions((current) =>
                                    current.map((item) =>
                                      item.id === row.id
                                        ? {
                                            ...item,
                                            title: event.target.value,
                                          }
                                        : item,
                                    ),
                                  )
                                }
                              />
                            </label>
                            <div className="workflowBindingGrid">
                              {proposalSpec?.payload_fields.map((field) => {
                                const binding = row.bindings[field.name] ?? {
                                  mode: "constant" as const,
                                  value: "",
                                };
                                return (
                                  <div
                                    className="workflowBinding"
                                    key={field.name}
                                  >
                                    <div>
                                      <strong>{field.label}</strong>
                                      <small>
                                        {field.name}
                                        {field.required ? " · 필수" : ""}
                                      </small>
                                    </div>
                                    <select
                                      value={
                                        binding.mode === "fact"
                                          ? "fact:" + binding.value
                                          : "constant"
                                      }
                                      onChange={(event) => {
                                        const value = event.target.value;
                                        setActions((current) =>
                                          current.map((item) => {
                                            if (item.id !== row.id) return item;
                                            return {
                                              ...item,
                                              bindings: {
                                                ...item.bindings,
                                                [field.name]: value.startsWith(
                                                  "fact:",
                                                )
                                                  ? {
                                                      mode: "fact",
                                                      value: value.slice(5),
                                                    }
                                                  : {
                                                      mode: "constant",
                                                      value:
                                                        item.bindings[
                                                          field.name
                                                        ]?.mode ===
                                                        "constant"
                                                          ? item.bindings[
                                                              field.name
                                                            ].value
                                                          : "",
                                                    },
                                              },
                                            };
                                          }),
                                        );
                                      }}
                                    >
                                      <option value="constant">고정값 입력</option>
                                      {facts.map((fact) => (
                                        <option
                                          key={fact.field}
                                          value={"fact:" + fact.field}
                                        >
                                          Event · {fact.label}
                                        </option>
                                      ))}
                                    </select>
                                    {binding.mode === "constant" ? (
                                      field.type === "boolean" ? (
                                        <select
                                          value={binding.value}
                                          onChange={(event) =>
                                            setActions((current) =>
                                              current.map((item) =>
                                                item.id === row.id
                                                  ? {
                                                      ...item,
                                                      bindings: {
                                                        ...item.bindings,
                                                        [field.name]: {
                                                          mode: "constant",
                                                          value:
                                                            event.target.value,
                                                        },
                                                      },
                                                    }
                                                  : item,
                                              ),
                                            )
                                          }
                                        >
                                          <option value="">선택</option>
                                          <option value="true">true</option>
                                          <option value="false">false</option>
                                        </select>
                                      ) : (
                                        <input
                                          value={binding.value}
                                          onChange={(event) =>
                                            setActions((current) =>
                                              current.map((item) =>
                                                item.id === row.id
                                                  ? {
                                                      ...item,
                                                      bindings: {
                                                        ...item.bindings,
                                                        [field.name]: {
                                                          mode: "constant",
                                                          value:
                                                            event.target.value,
                                                        },
                                                      },
                                                    }
                                                  : item,
                                              ),
                                            )
                                          }
                                          placeholder={
                                            field.type === "number"
                                              ? "숫자"
                                              : "고정값"
                                          }
                                        />
                                      )
                                    ) : (
                                      <code>$fact.{binding.value}</code>
                                    )}
                                  </div>
                                );
                              })}
                            </div>
                          </>
                        ) : (
                          <>
                            <select
                              value={row.code}
                              onChange={(event) =>
                                changeTaskType(row.id, event.target.value)
                              }
                            >
                              {catalog.safe_tasks.map((item) => (
                                <option
                                  key={item.task_type}
                                  value={item.task_type}
                                >
                                  {item.label}
                                </option>
                              ))}
                            </select>
                            <p>{taskSpec?.description}</p>
                            <div className="workflowTaskParams">
                              {taskSpec?.params.map((param) => (
                                <label key={param.name}>
                                  <span>{param.label}</span>
                                  {param.type === "boolean" ? (
                                    <select
                                      value={row.params[param.name] ?? ""}
                                      onChange={(event) =>
                                        setActions((current) =>
                                          current.map((item) =>
                                            item.id === row.id
                                              ? {
                                                  ...item,
                                                  params: {
                                                    ...item.params,
                                                    [param.name]:
                                                      event.target.value,
                                                  },
                                                }
                                              : item,
                                          ),
                                        )
                                      }
                                    >
                                      <option value="true">true</option>
                                      <option value="false">false</option>
                                    </select>
                                  ) : (
                                    <input
                                      type={
                                        param.type === "number"
                                          ? "number"
                                          : "text"
                                      }
                                      min={param.min}
                                      value={row.params[param.name] ?? ""}
                                      onChange={(event) =>
                                        setActions((current) =>
                                          current.map((item) =>
                                            item.id === row.id
                                              ? {
                                                  ...item,
                                                  params: {
                                                    ...item.params,
                                                    [param.name]:
                                                      event.target.value,
                                                  },
                                                }
                                              : item,
                                          ),
                                        )
                                      }
                                    />
                                  )}
                                </label>
                              ))}
                              {!taskSpec?.params.length ? (
                                <span className="workflowEmptyHint">
                                  추가 파라미터 없음
                                </span>
                              ) : null}
                            </div>
                          </>
                        )}
                      </div>
                    );
                  })}
                  {!actions.length ? (
                    <p className="workflowEmptyHint">
                      액션이 없으면 실행 이력만 기록됩니다.
                    </p>
                  ) : null}
                </div>
                <div className="workflowAddActions">
                  <button
                    className="ghostButton"
                    type="button"
                    onClick={addProposal}
                  >
                    + 승인 Proposal
                  </button>
                  <button
                    className="ghostButton"
                    type="button"
                    onClick={addTask}
                  >
                    + 안전 Task
                  </button>
                </div>
              </div>
            </article>

            <div className="workflowConnector">→</div>

            <article className="workflowNode safetyNode">
              <div className="workflowNodeNo">4</div>
              <div>
                <span className="eyebrow">SAFETY GATE</span>
                <h3>
                  {catalog.risk_modes.find(
                    (row) => row.value === riskMode,
                  )?.label ?? riskMode}
                </h3>
                <p>
                  {catalog.risk_modes.find(
                    (row) => row.value === riskMode,
                  )?.description ?? ""}
                </p>
                <div className="workflowSafetyRoute">
                  {riskMode === "suggest" ? (
                    <>
                      <span>Event</span><b>→</b><span>Draft Proposal</span>
                    </>
                  ) : riskMode === "auto_safe" ? (
                    <>
                      <span>Safe Task</span><b>→</b><span>Queue</span>
                      <span>External</span><b>→</b><span>Approval</span>
                    </>
                  ) : (
                    <>
                      <span>Proposal</span><b>→</b><span>Approval</span>
                      <b>→</b><span>Outbox</span><b>→</b><span>Worker</span>
                    </>
                  )}
                </div>
                <small>
                  위험 작업 숨김: {catalog.dangerous_tasks_hidden.join(", ")}
                </small>
              </div>
            </article>
          </div>

          <div className="workflowBuilderFooter">
            <div>
              {builderIssues.length ? (
                <div className="workflowIssueList">
                  {builderIssues.slice(0, 4).map((issue) => (
                    <span key={issue}>• {issue}</span>
                  ))}
                  {builderIssues.length > 4 ? (
                    <span>외 {builderIssues.length - 4}건</span>
                  ) : null}
                </div>
              ) : (
                <span className="workflowReady">
                  ✓ 저장 가능한 Workflow입니다.
                </span>
              )}
            </div>
            <button
              className="primaryButton"
              type="submit"
              disabled={builderIssues.length > 0}
            >
              {ruleId ? "Workflow 수정 저장" : "Workflow 저장"}
            </button>
          </div>
        </form>
      </section>

      <section className="panel workflowRuleLibrary">
        <div className="panelHead">
          <div>
            <span className="eyebrow">WORKFLOW LIBRARY</span>
            <h2>Event Workflows</h2>
          </div>
          <span className="muted">{data.rules.length} rules · tenant scoped</span>
        </div>

        <div className="workflowRuleGrid">
          {data.rules.map((row) => (
            <article className="workflowRuleCard" key={row.id}>
              <div className="workflowRuleCardHead">
                <div>
                  <strong>{row.name}</strong>
                  <small>{row.description || "설명 없음"}</small>
                </div>
                <span
                  className={
                    row.risk_mode === "auto_safe"
                      ? "statePill"
                      : "riskPill"
                  }
                >
                  {row.risk_mode}
                </span>
              </div>
              <div className="workflowMiniFlow">
                <span>
                  <small>WHEN</small>
                  {catalog.triggers.find(
                    (item) => item.event_type === row.trigger_type,
                  )?.label ?? row.trigger_type}
                </span>
                <b>→</b>
                <span>
                  <small>IF</small>
                  {row.conditions.length
                    ? row.conditions.length + " conditions"
                    : "always"}
                </span>
                <b>→</b>
                <span>
                  <small>THEN</small>
                  {row.actions.length
                    ? row.actions.length + " actions"
                    : "journal only"}
                </span>
              </div>
              <div className="workflowRuleStats">
                <span>Priority {row.priority}</span>
                <span>Trigger {row.trigger_count}</span>
                <span>
                  {row.last_triggered_at
                    ? new Date(row.last_triggered_at).toLocaleString("ko-KR")
                    : "아직 실행 없음"}
                </span>
              </div>
              <div className="workflowRuleActions">
                <button
                  className="ghostButton"
                  type="button"
                  onClick={() => loadRule(row)}
                >
                  편집
                </button>
                <form action={setWorkflowEnabled}>
                  <input type="hidden" name="rule_id" value={row.id} />
                  <input
                    type="hidden"
                    name="enabled"
                    value={row.enabled ? "false" : "true"}
                  />
                  <button
                    className={row.enabled ? "statePill" : "riskPill"}
                    type="submit"
                  >
                    {row.enabled ? "ON" : "OFF"}
                  </button>
                </form>
              </div>
            </article>
          ))}
          {!data.rules.length ? (
            <div className="emptyCell">아직 저장된 Workflow가 없습니다.</div>
          ) : null}
        </div>
      </section>
    </>
  );
}
