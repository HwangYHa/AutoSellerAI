"""Tenant-scoped event workflow engine for Commerce OS v4.

Rules are deliberately conservative:
- suggest creates a draft action proposal.
- approval creates an approval-required proposal.
- auto_safe may enqueue only known safe background tasks.
External marketplace/supplier mutations never bypass Approval/Outbox.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from app.db import get_db
from app.os.automation_models import OSAIActionProposal, OSAutomationRule, OSAutomationRun
from app.os.saas_models import DEFAULT_TENANT_ID
from app.os.schema import ensure_os_schema
from app.os.tasks import TASK_DEFAULT_QUEUES, enqueue_task


_DANGEROUS_TASK_TYPES = {"listing_publish", "supplier_order", "marketplace_command"}


_CONDITION_OPERATORS = (
    {"value": "eq", "label": "같음", "types": ["string", "number", "boolean"]},
    {"value": "ne", "label": "같지 않음", "types": ["string", "number", "boolean"]},
    {"value": "gt", "label": "초과", "types": ["number"]},
    {"value": "gte", "label": "이상", "types": ["number"]},
    {"value": "lt", "label": "미만", "types": ["number"]},
    {"value": "lte", "label": "이하", "types": ["number"]},
    {"value": "in", "label": "목록에 포함", "types": ["string", "number"]},
    {"value": "not_in", "label": "목록에 미포함", "types": ["string", "number"]},
    {"value": "truthy", "label": "참/존재", "types": ["boolean", "string", "number"]},
    {"value": "falsy", "label": "거짓/비어있음", "types": ["boolean", "string", "number"]},
    {"value": "is_null", "label": "값 없음", "types": ["string", "number", "boolean", "datetime"]},
    {"value": "not_null", "label": "값 있음", "types": ["string", "number", "boolean", "datetime"]},
)
_CONDITION_OPERATOR_VALUES = {row["value"] for row in _CONDITION_OPERATORS}

_WORKFLOW_TRIGGER_CATALOG: dict[str, dict[str, Any]] = {
    "order.collected": {
        "label": "신규 주문 수집",
        "group": "주문",
        "description": "판매채널에서 새 주문이 Canonical Order로 수집됐을 때",
        "facts": [
            ("order_id", "주문 ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("status", "주문 상태", "string"),
            ("ordered_at", "주문 시각", "datetime"),
        ],
    },
    "order_item.collected": {
        "label": "신규 주문상품 수집",
        "group": "주문",
        "description": "주문상품이 Canonical Order Item으로 생성됐을 때",
        "facts": [
            ("order_item_id", "주문상품 ID", "number"),
            ("order_id", "주문 ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("external_item_id", "외부 Item ID", "string"),
            ("product_id", "상품 ID", "number"),
            ("quantity", "수량", "number"),
            ("unit_sale_price_krw", "단가", "number"),
            ("status", "주문상품 상태", "string"),
            ("exception_code", "예외 코드", "string"),
        ],
    },
    "fulfillment.collected": {
        "label": "발주/배송 정보 수집",
        "group": "발주·배송",
        "description": "공급처 발주/배송 Fulfillment가 수집됐을 때",
        "facts": [
            ("fulfillment_id", "Fulfillment ID", "number"),
            ("order_item_id", "주문상품 ID", "number"),
            ("supplier_code", "공급처", "string"),
            ("supplier_order_id", "공급처 주문번호", "string"),
            ("status", "Fulfillment 상태", "string"),
            ("tracking_number_present", "송장 존재", "boolean"),
        ],
    },
    "tracking.registered": {
        "label": "판매채널 송장등록 완료",
        "group": "발주·배송",
        "description": "승인된 송장이 판매채널에 정상 등록된 뒤",
        "facts": [
            ("fulfillment_id", "Fulfillment ID", "number"),
            ("order_id", "주문 ID", "number"),
            ("order_item_id", "주문상품 ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("external_order_item_id", "외부 Item ID", "string"),
            ("delivery_company", "택배사", "string"),
            ("tracking_number", "송장번호", "string"),
            ("operation_id", "Operation ID", "number"),
        ],
    },
    "settlement.updated": {
        "label": "정산/P&L 갱신",
        "group": "정산",
        "description": "판매채널 정산이 Order Item P&L 원장에 반영됐을 때",
        "facts": [
            ("order_item_id", "주문상품 ID", "number"),
            ("order_id", "주문 ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("gross_revenue_krw", "매출", "number"),
            ("supply_cost_krw", "공급가", "number"),
            ("platform_fee_krw", "플랫폼 수수료", "number"),
            ("shipping_cost_krw", "배송비", "number"),
            ("ad_cost_krw", "광고비", "number"),
            ("return_cost_krw", "반품비", "number"),
            ("tax_cost_krw", "세금", "number"),
            ("net_profit_krw", "순이익", "number"),
            ("status", "정산 상태", "string"),
        ],
    },
    "inventory.observed.changed": {
        "label": "검증 재고 변경",
        "group": "재고",
        "description": "검증된 공급처 재고 관측값이 변경됐을 때",
        "facts": [
            ("product_id", "상품 ID", "number"),
            ("sku", "SKU", "string"),
            ("previous_stock", "이전 재고", "number"),
            ("stock", "현재 재고", "number"),
            ("threshold", "안전+예약 기준", "number"),
            ("risk", "재고 위험", "string"),
            ("stock_verified", "재고 검증", "boolean"),
            ("low_stock_confirmations", "저재고 연속확인", "number"),
            ("restock_confirmations", "복구 연속확인", "number"),
            ("auto_sold_out", "자동품절 상태", "boolean"),
        ],
    },
    "inventory.automation.proposed": {
        "label": "재고 자동화 제안 생성",
        "group": "재고",
        "description": "품절/복구 자동화가 승인 Proposal을 생성했을 때",
        "facts": [
            ("product_id", "상품 ID", "number"),
            ("sku", "SKU", "string"),
            ("action", "재고 액션", "string"),
            ("stock", "검증 재고", "number"),
            ("threshold", "안전+예약 기준", "number"),
            ("proposal_count", "Proposal 수", "number"),
            ("marketplace_mutations_performed", "외부 변경 수", "number"),
        ],
    },
    "order_item.shipment_hold.changed": {
        "label": "출고 보류 상태 변경",
        "group": "주문",
        "description": "운영자가 주문상품 출고 보류/해제를 변경했을 때",
        "facts": [
            ("order_item_id", "주문상품 ID", "number"),
            ("shipment_hold", "출고 보류", "boolean"),
            ("previous_hold", "이전 보류", "boolean"),
            ("reason", "사유", "string"),
            ("previous_reason", "이전 사유", "string"),
            ("actor", "실행자", "string"),
        ],
    },
    "claim.received": {
        "label": "클레임 접수",
        "group": "클레임",
        "description": "취소/반품/교환 클레임이 처음 수집됐을 때",
        "facts": [
            ("claim_id", "Claim ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_claim_id", "외부 Claim ID", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("external_item_id", "외부 Item ID", "string"),
            ("claim_type", "클레임 유형", "string"),
            ("status", "상태", "string"),
            ("raw_status", "원본 상태", "string"),
            ("reason", "사유", "string"),
            ("active", "활성 Claim", "boolean"),
            ("order_id", "주문 ID", "number"),
            ("order_item_id", "주문상품 ID", "number"),
            ("shipment_blocked", "출고 차단", "boolean"),
        ],
    },
    "claim.status.changed": {
        "label": "클레임 상태 변경",
        "group": "클레임",
        "description": "클레임 Canonical 상태가 변경됐을 때",
        "facts": [
            ("claim_id", "Claim ID", "number"),
            ("platform", "판매채널", "string"),
            ("external_claim_id", "외부 Claim ID", "string"),
            ("external_order_id", "외부 주문번호", "string"),
            ("external_item_id", "외부 Item ID", "string"),
            ("claim_type", "클레임 유형", "string"),
            ("status", "현재 상태", "string"),
            ("previous_status", "이전 상태", "string"),
            ("raw_status", "원본 상태", "string"),
            ("reason", "사유", "string"),
            ("active", "활성 Claim", "boolean"),
            ("order_id", "주문 ID", "number"),
            ("order_item_id", "주문상품 ID", "number"),
            ("shipment_blocked", "출고 차단", "boolean"),
        ],
    },
    "claim.state.conflict": {
        "label": "클레임 상태 충돌",
        "group": "클레임",
        "description": "마켓 관측 상태를 Canonical 상태머신에 안전하게 적용할 수 없을 때",
        "facts": [
            ("claim_id", "Claim ID", "number"),
            ("canonical_status", "현재 Canonical 상태", "string"),
            ("observed_status", "관측 상태", "string"),
            ("raw_status", "원본 상태", "string"),
            ("platform", "판매채널", "string"),
            ("external_claim_id", "외부 Claim ID", "string"),
        ],
    },
    # Backward-compatible event codes used by existing rules/tests.
    "supplier.cost.changed": {
        "label": "공급가 변경 (호환 이벤트)",
        "group": "가격",
        "description": "기존 공급가 변경 Workflow와 호환되는 이벤트 코드",
        "facts": [
            ("product_id", "상품 ID", "number"),
            ("sku", "SKU", "string"),
            ("old_cost", "이전 공급가", "number"),
            ("new_cost", "현재 공급가", "number"),
            ("margin_rate", "마진율", "number"),
        ],
    },
    "inventory.observed": {
        "label": "재고 관측 (호환 이벤트)",
        "group": "재고",
        "description": "기존 재고 Workflow 호환 이벤트",
        "facts": [("product_id", "상품 ID", "number"), ("stock", "재고", "number")],
    },
    "timer.inventory": {
        "label": "재고 타이머 (호환 이벤트)",
        "group": "시스템",
        "description": "기존 주기 Workflow 호환 이벤트",
        "facts": [("tick", "Tick", "number")],
    },
    "product.ready": {
        "label": "상품 준비완료 (호환 이벤트)",
        "group": "상품",
        "description": "기존 상품 준비 Workflow 호환 이벤트",
        "facts": [("product_id", "상품 ID", "number")],
    },
}

_VISUAL_SAFE_TASKS: dict[str, dict[str, Any]] = {
    "order_sync": {
        "label": "주문 동기화",
        "description": "쿠팡·스마트스토어 주문을 읽기 전용으로 수집 후 Canonical DB에 반영",
        "params": [{"name": "hours", "label": "조회시간", "type": "number", "default": 24, "min": 1}],
    },
    "claim_sync": {
        "label": "클레임 동기화",
        "description": "취소·반품·교환 상태를 수집",
        "params": [{"name": "hours", "label": "조회시간", "type": "number", "default": 24, "min": 1}],
    },
    "inquiry_sync": {
        "label": "문의 동기화",
        "description": "상품/고객 문의를 읽기 전용으로 수집",
        "params": [],
    },
    "settlement_sync": {
        "label": "정산 동기화",
        "description": "판매채널 정산 데이터를 수집해 P&L 원장을 갱신",
        "params": [{"name": "days", "label": "조회일수", "type": "number", "default": 7, "min": 1}],
    },
    "inventory_automation": {
        "label": "재고 자동화 평가",
        "description": "검증된 재고만 평가하고 외부 변경은 Proposal로 생성",
        "params": [{"name": "confirmations", "label": "연속확인 횟수", "type": "number", "default": 2, "min": 2}],
    },
    "payment_sync": {
        "label": "결제상태 동기화",
        "description": "공급처 결제 세션 상태를 갱신",
        "params": [{"name": "limit", "label": "최대건수", "type": "number", "default": 100, "min": 1}],
    },
    "fulfillment_cycle": {
        "label": "발주·배송 Cycle",
        "description": "승인/발주/송장 처리 상태를 진행",
        "params": [{"name": "limit", "label": "최대건수", "type": "number", "default": 100, "min": 1}],
    },
    "pricing_watch": {
        "label": "가격·마진 감시",
        "description": "공급가/판매가 변화를 감시하고 가격 정책을 평가",
        "params": [
            {"name": "max_supplier_items", "label": "최대 공급상품", "type": "number", "default": 500, "min": 1},
            {"name": "live", "label": "Live 조회", "type": "boolean", "default": True},
        ],
    },
    "data_reconcile": {
        "label": "데이터 그래프 정합성",
        "description": "로컬 identity/data graph를 안전하게 재조정",
        "params": [{"name": "remote", "label": "원격 Identity 조회", "type": "boolean", "default": False}],
    },
    "catalog_sync": {
        "label": "상품 카탈로그 동기화",
        "description": "판매채널 상품 카탈로그를 수집",
        "params": [],
    },
}

_VISUAL_PROPOSAL_ACTIONS: dict[str, dict[str, Any]] = {
    "marketplace.price.update": {
        "label": "판매가 변경 승인",
        "description": "가격 변경 Proposal을 만들고 승인 후에만 마켓에 반영",
        "risk_level": "high",
        "payload_fields": [
            {"name": "platform", "label": "판매채널", "type": "string", "required": True},
            {"name": "external_product_id", "label": "외부 상품 ID", "type": "string", "required": True},
            {"name": "price_krw", "label": "변경 판매가", "type": "number", "required": True},
        ],
    },
    "marketplace.stock.update": {
        "label": "재고 변경 승인",
        "description": "재고 변경 Proposal을 만들고 승인 후에만 마켓에 반영",
        "risk_level": "high",
        "payload_fields": [
            {"name": "platform", "label": "판매채널", "type": "string", "required": True},
            {"name": "external_product_id", "label": "외부 상품 ID", "type": "string", "required": True},
            {"name": "external_item_id", "label": "외부 옵션 ID", "type": "string", "required": False},
            {"name": "quantity", "label": "변경 재고", "type": "number", "required": True},
        ],
    },
    "marketplace.tracking.register": {
        "label": "송장 등록 승인",
        "description": "송장 등록 Proposal을 만들고 승인 후에만 마켓에 반영",
        "risk_level": "high",
        "payload_fields": [
            {"name": "platform", "label": "판매채널", "type": "string", "required": True},
            {"name": "external_order_id", "label": "외부 주문번호", "type": "string", "required": True},
            {"name": "external_order_item_id", "label": "외부 주문상품 ID", "type": "string", "required": True},
            {"name": "delivery_company", "label": "택배사", "type": "string", "required": True},
            {"name": "tracking_number", "label": "송장번호", "type": "string", "required": True},
        ],
    },
}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))


def _loads(value: str, default: Any) -> Any:
    try:
        parsed = json.loads(value or "")
        return parsed if parsed is not None else default
    except Exception:
        return default


def workflow_builder_catalog() -> dict[str, Any]:
    triggers = []
    for event_type, spec in _WORKFLOW_TRIGGER_CATALOG.items():
        triggers.append({
            "event_type": event_type,
            "label": spec["label"],
            "group": spec["group"],
            "description": spec["description"],
            "facts": [
                {"field": field, "label": label, "type": value_type}
                for field, label, value_type in spec["facts"]
            ],
        })
    return {
        "triggers": triggers,
        "condition_operators": list(_CONDITION_OPERATORS),
        "risk_modes": [
            {
                "value": "suggest",
                "label": "제안만",
                "description": "Draft Proposal만 생성하며 외부 변경은 수행하지 않습니다.",
            },
            {
                "value": "approval",
                "label": "승인 필수",
                "description": "Action Proposal → Approval을 만들고 승인 후에만 외부 변경이 가능합니다.",
            },
            {
                "value": "auto_safe",
                "label": "안전 작업 자동",
                "description": "허용된 읽기/동기화 작업만 자동 실행하고 외부 변경은 여전히 승인 경로를 사용합니다.",
            },
        ],
        "proposal_actions": [
            {"action_type": key, **value}
            for key, value in _VISUAL_PROPOSAL_ACTIONS.items()
        ],
        "safe_tasks": [
            {"task_type": key, **value}
            for key, value in _VISUAL_SAFE_TASKS.items()
        ],
        "binding_syntax": "$fact.<field>",
        "dangerous_tasks_hidden": sorted(_DANGEROUS_TASK_TYPES),
    }


def _trigger_fact_fields(trigger_type: str) -> set[str] | None:
    spec = _WORKFLOW_TRIGGER_CATALOG.get(str(trigger_type or ""))
    if spec is None:
        return None
    return {str(field) for field, _, _ in spec["facts"]}


def _fact_binding_paths(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str) and value.startswith("$fact."):
        found.append(value[6:])
    elif isinstance(value, dict):
        for child in value.values():
            found.extend(_fact_binding_paths(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_fact_binding_paths(child))
    return found


def _validate_rule_definition(
    *,
    trigger_type: str,
    conditions: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    risk_mode: str,
) -> list[str]:
    warnings: list[str] = []
    known_fields = _trigger_fact_fields(trigger_type)

    for index, condition in enumerate(conditions):
        if not isinstance(condition, dict):
            raise ValueError(f"IF 조건 #{index + 1}은 객체여야 합니다.")
        field = str(condition.get("field") or "").strip()
        op = str(condition.get("op") or "").strip().lower()
        if not field:
            raise ValueError(f"IF 조건 #{index + 1}의 field가 필요합니다.")
        if op not in _CONDITION_OPERATOR_VALUES:
            raise ValueError(f"IF 조건 #{index + 1}의 operator가 지원되지 않습니다: {op}")
        if known_fields is not None and field not in known_fields:
            raise ValueError(
                f"Trigger {trigger_type}에 없는 fact field입니다: {field}"
            )
        if op in {"in", "not_in"} and not isinstance(condition.get("value"), list):
            raise ValueError(f"IF 조건 #{index + 1}의 {op} 값은 배열이어야 합니다.")
        if op not in {"truthy", "falsy", "is_null", "not_null"} and "value" not in condition:
            raise ValueError(f"IF 조건 #{index + 1}의 비교값이 필요합니다.")

    for index, action in enumerate(actions):
        if not isinstance(action, dict):
            raise ValueError(f"THEN 액션 #{index + 1}은 객체여야 합니다.")
        kind = str(action.get("type") or "proposal").strip().lower()
        if kind not in {"proposal", "task"}:
            raise ValueError(f"THEN 액션 #{index + 1} type은 proposal/task만 지원합니다.")

        payload = action.get("payload") or {}
        if not isinstance(payload, dict):
            raise ValueError(f"THEN 액션 #{index + 1} payload는 객체여야 합니다.")

        if kind == "task":
            task_type = str(action.get("task_type") or "").strip()
            if task_type not in TASK_DEFAULT_QUEUES:
                raise ValueError(f"지원하지 않는 task_type입니다: {task_type}")
            if task_type in _DANGEROUS_TASK_TYPES:
                warnings.append(
                    f"{task_type}은 auto_safe에서도 직접 실행되지 않고 Proposal로 강등됩니다."
                )
            elif risk_mode != "auto_safe":
                warnings.append(
                    f"{task_type} task는 risk_mode={risk_mode}에서 Proposal로 처리됩니다."
                )
        else:
            action_type = str(action.get("action_type") or "").strip()
            if not action_type:
                raise ValueError(f"THEN Proposal #{index + 1}의 action_type이 필요합니다.")
            spec = _VISUAL_PROPOSAL_ACTIONS.get(action_type)
            if spec is None:
                warnings.append(
                    f"{action_type}은 Visual Builder 승인 실행 카탈로그 밖의 Proposal입니다."
                )
            else:
                required = {
                    str(field["name"])
                    for field in spec["payload_fields"]
                    if bool(field.get("required"))
                }
                missing = sorted(required - set(payload))
                if missing:
                    warnings.append(
                        f"{action_type} 실행 필수 payload가 아직 없습니다: {', '.join(missing)}"
                    )

        if known_fields is not None:
            for path in _fact_binding_paths(payload):
                if path.split(".", 1)[0] not in known_fields:
                    raise ValueError(
                        f"Trigger {trigger_type}에 없는 fact binding입니다: $fact.{path}"
                    )

    return warnings


def _resolve_fact_bindings(value: Any, facts: dict[str, Any]) -> Any:
    if isinstance(value, str) and value.startswith("$fact."):
        path = value[6:]
        resolved = _lookup(facts, path)
        if resolved is None:
            raise ValueError(f"Workflow fact binding 값을 찾을 수 없습니다: {value}")
        return resolved
    if isinstance(value, dict):
        return {
            str(key): _resolve_fact_bindings(child, facts)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [_resolve_fact_bindings(child, facts) for child in value]
    return value


def _lookup(facts: dict[str, Any], path: str) -> Any:
    current: Any = facts
    for token in str(path or "").split("."):
        if not token:
            continue
        if not isinstance(current, dict) or token not in current:
            return None
        current = current[token]
    return current


def _condition_matches(condition: dict[str, Any], facts: dict[str, Any]) -> bool:
    actual = _lookup(facts, str(condition.get("field") or ""))
    expected = condition.get("value")
    op = str(condition.get("op") or "eq").lower()

    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "gt":
        return actual is not None and actual > expected
    if op == "gte":
        return actual is not None and actual >= expected
    if op == "lt":
        return actual is not None and actual < expected
    if op == "lte":
        return actual is not None and actual <= expected
    if op == "in":
        return actual in (expected or [])
    if op == "not_in":
        return actual not in (expected or [])
    if op == "truthy":
        return bool(actual)
    if op == "falsy":
        return not bool(actual)
    if op == "is_null":
        return actual is None
    if op == "not_null":
        return actual is not None
    raise ValueError(f"지원하지 않는 workflow condition operator: {op}")


def _rule_matches(rule: OSAutomationRule, event_type: str, facts: dict[str, Any]) -> bool:
    if not rule.enabled or str(rule.trigger_type) != str(event_type):
        return False
    conditions = _loads(rule.conditions_json, [])
    if not isinstance(conditions, list):
        return False
    return all(
        _condition_matches(condition, facts)
        for condition in conditions
        if isinstance(condition, dict)
    )


def list_automation_rules(tenant_id: int = DEFAULT_TENANT_ID) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAutomationRule)
            .filter(OSAutomationRule.tenant_id == int(tenant_id))
            .order_by(OSAutomationRule.priority.asc(), OSAutomationRule.id.asc())
            .all()
        )
        return [{
            "id": int(row.id),
            "name": row.name,
            "description": row.description,
            "trigger_type": row.trigger_type,
            "conditions": _loads(row.conditions_json, []),
            "actions": _loads(row.actions_json, []),
            "risk_mode": row.risk_mode,
            "enabled": bool(row.enabled),
            "priority": int(row.priority or 100),
            "trigger_count": int(row.trigger_count or 0),
            "last_triggered_at": row.last_triggered_at,
            "last_result": _loads(row.last_result_json, {}),
            "updated_at": row.updated_at,
        } for row in rows]


def save_automation_rule(
    *,
    tenant_id: int,
    name: str,
    trigger_type: str,
    conditions: list[dict[str, Any]],
    actions: list[dict[str, Any]],
    description: str = "",
    risk_mode: str = "approval",
    enabled: bool = True,
    priority: int = 100,
    rule_id: int | None = None,
) -> dict[str, Any]:
    ensure_os_schema()
    mode = str(risk_mode or "approval").lower()
    if mode not in {"suggest", "approval", "auto_safe"}:
        raise ValueError("risk_mode은 suggest/approval/auto_safe 중 하나여야 합니다.")
    if not str(name or "").strip() or not str(trigger_type or "").strip():
        raise ValueError("workflow 이름과 trigger_type이 필요합니다.")
    if not isinstance(conditions, list) or not isinstance(actions, list):
        raise ValueError("conditions/actions는 배열이어야 합니다.")

    validation_warnings = _validate_rule_definition(
        trigger_type=str(trigger_type).strip(),
        conditions=conditions,
        actions=actions,
        risk_mode=mode,
    )

    with get_db() as db:
        row = None
        if rule_id:
            row = db.query(OSAutomationRule).filter(
                OSAutomationRule.id == int(rule_id),
                OSAutomationRule.tenant_id == int(tenant_id),
            ).first()
            if row is None:
                raise LookupError("workflow rule not found")
        if row is None:
            row = OSAutomationRule(tenant_id=int(tenant_id))
            db.add(row)

        row.name = str(name).strip()[:180]
        row.description = str(description or "")[:500]
        row.trigger_type = str(trigger_type).strip()[:120]
        row.conditions_json = _dumps(conditions)
        row.actions_json = _dumps(actions)
        row.risk_mode = mode
        row.enabled = bool(enabled)
        row.priority = max(0, min(int(priority), 10000))
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "rule_id": int(row.id),
            "enabled": bool(row.enabled),
            "validation_warnings": validation_warnings,
        }


def set_automation_rule_enabled(tenant_id: int, rule_id: int, enabled: bool) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        row = db.query(OSAutomationRule).filter(
            OSAutomationRule.id == int(rule_id),
            OSAutomationRule.tenant_id == int(tenant_id),
        ).first()
        if row is None:
            raise LookupError("workflow rule not found")
        row.enabled = bool(enabled)
        db.commit()
        return {"ok": True, "rule_id": int(row.id), "enabled": bool(row.enabled)}


def _proposal_key(rule_id: int, event_type: str, facts: dict[str, Any], action_index: int) -> str:
    raw = _dumps({
        "rule_id": int(rule_id),
        "event_type": str(event_type),
        "facts": facts,
        "action_index": int(action_index),
    })
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
    return f"workflow:{rule_id}:{digest}"


def _stage_proposal(
    *,
    tenant_id: int,
    rule: OSAutomationRule,
    event_type: str,
    facts: dict[str, Any],
    action: dict[str, Any],
    action_index: int,
    status: str,
) -> dict[str, Any]:
    key = _proposal_key(rule.id, event_type, facts, action_index)
    with get_db() as db:
        row = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.tenant_id == int(tenant_id),
            OSAIActionProposal.proposal_key == key,
        ).first()
        if row is None:
            row = OSAIActionProposal(
                tenant_id=int(tenant_id),
                proposal_key=key,
                source="workflow",
                title=str(action.get("title") or rule.name)[:240],
                summary=str(action.get("summary") or rule.description or "")[:4000],
                action_type=str(
                    action.get("action_type")
                    or action.get("task_type")
                    or action.get("type")
                    or ""
                )[:120],
                payload_json=_dumps(action.get("payload") or {}),
                evidence_json=_dumps({
                    "rule_id": int(rule.id),
                    "event_type": event_type,
                    "facts": facts,
                }),
                risk_level=str(action.get("risk_level") or "medium")[:30],
                status=status,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        proposal_id = int(row.id)
        proposal_key = row.proposal_key
        proposal_status = row.status
        proposal_action_type = row.action_type

    approval_id = None
    approval_error = ""
    if proposal_status == "approval_required":
        from app.os.proposal_approval import SUPPORTED_PROPOSAL_ACTIONS, ensure_proposal_approval
        if proposal_action_type in SUPPORTED_PROPOSAL_ACTIONS:
            try:
                approval = ensure_proposal_approval(
                    tenant_id=int(tenant_id),
                    proposal_id=proposal_id,
                    requested_by="workflow",
                )
                approval_id = int(approval["approval_id"])
            except Exception as exc:
                approval_error = f"{type(exc).__name__}: {exc}"

    return {
        "proposal_id": proposal_id,
        "proposal_key": proposal_key,
        "status": proposal_status,
        "action_type": proposal_action_type,
        "approval_id": approval_id,
        "approval_error": approval_error,
    }


def process_automation_event(
    *,
    tenant_id: int,
    event_type: str,
    facts: dict[str, Any],
    source_event_id: str = "",
) -> dict[str, Any]:
    """Evaluate an event, journal each matched rule, and execute only safe actions."""
    ensure_os_schema()
    tid = int(tenant_id)
    event_code = str(event_type or "").strip()
    source_id = str(source_event_id or "")

    with get_db() as db:
        rules = (
            db.query(OSAutomationRule)
            .filter(
                OSAutomationRule.tenant_id == tid,
                OSAutomationRule.enabled.is_(True),
                OSAutomationRule.trigger_type == event_code,
            )
            .order_by(OSAutomationRule.priority.asc(), OSAutomationRule.id.asc())
            .all()
        )
        matched = [row for row in rules if _rule_matches(row, event_code, facts)]
        rule_snapshots = [{
            "id": int(row.id),
            "risk_mode": row.risk_mode,
            "actions": _loads(row.actions_json, []),
            "name": row.name,
            "description": row.description,
        } for row in matched]

    results: list[dict[str, Any]] = []
    for snapshot in rule_snapshots:
        rule_id = int(snapshot["id"])
        mode = str(snapshot["risk_mode"])
        actions = snapshot["actions"] if isinstance(snapshot["actions"], list) else []

        with get_db() as db:
            run = OSAutomationRun(
                tenant_id=tid,
                rule_id=rule_id,
                rule_name=str(snapshot["name"] or ""),
                event_type=event_code,
                source_event_id=source_id,
                facts_json=_dumps(facts or {}),
                status="running",
                action_count=0,
                result_json="{}",
                error="",
                started_at=datetime.utcnow(),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            run_id = int(run.id)

        rule_result: dict[str, Any] = {
            "run_id": run_id,
            "rule_id": rule_id,
            "rule_name": snapshot["name"],
            "mode": mode,
            "actions": [],
        }
        run_status = "succeeded"
        run_error = ""

        try:
            with get_db() as db:
                rule = db.query(OSAutomationRule).filter_by(id=rule_id, tenant_id=tid).first()
                if rule is None:
                    raise LookupError("workflow rule disappeared during execution")

                for index, action in enumerate(actions):
                    if not isinstance(action, dict):
                        continue
                    action_type = str(action.get("type") or "proposal")
                    task_type = str(action.get("task_type") or "")
                    raw_payload = action.get("payload") if isinstance(action.get("payload"), dict) else {}
                    payload = _resolve_fact_bindings(raw_payload, facts)
                    resolved_action = dict(action)
                    resolved_action["payload"] = payload

                    if (
                        mode == "auto_safe"
                        and action_type == "task"
                        and task_type in TASK_DEFAULT_QUEUES
                        and task_type not in _DANGEROUS_TASK_TYPES
                    ):
                        action_result = enqueue_task(
                            task_type,
                            payload,
                            queue_name="auto",
                            dedupe_key=(
                                f"workflow:{rule_id}:{event_code}:{index}:"
                                f"{hashlib.sha1(_dumps(facts).encode()).hexdigest()[:16]}"
                            ),
                        )
                        rule_result["actions"].append({
                            "kind": "task",
                            "task_type": task_type,
                            "result": action_result,
                        })
                        if not action_result.get("ok"):
                            run_status = "partial"
                            run_error = str(action_result.get("error") or "safe task enqueue failed")
                    else:
                        proposal = _stage_proposal(
                            tenant_id=tid,
                            rule=rule,
                            event_type=event_code,
                            facts=facts,
                            action=resolved_action,
                            action_index=index,
                            status="draft" if mode == "suggest" else "approval_required",
                        )
                        rule_result["actions"].append({"kind": "proposal", **proposal})
                        if proposal.get("approval_error"):
                            run_status = "partial"
                            run_error = str(proposal["approval_error"])

                rule.trigger_count = int(rule.trigger_count or 0) + 1
                rule.last_triggered_at = datetime.utcnow()
                rule.last_result_json = _dumps(rule_result)
                db.commit()
        except Exception as exc:
            run_status = "failed"
            run_error = f"{type(exc).__name__}: {exc}"
            rule_result["error"] = run_error

        with get_db() as db:
            run = db.get(OSAutomationRun, run_id)
            if run:
                run.status = run_status
                run.action_count = len(rule_result["actions"])
                run.result_json = _dumps(rule_result)
                run.error = run_error[:4000]
                run.finished_at = datetime.utcnow()
                db.commit()

        results.append({**rule_result, "status": run_status})
        if run_status == "failed":
            raise RuntimeError(run_error)

    return {
        "ok": True,
        "event_type": event_code,
        "source_event_id": source_id,
        "matched_rules": len(results),
        "results": results,
    }


def list_automation_runs(
    tenant_id: int,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAutomationRun)
            .filter(OSAutomationRun.tenant_id == int(tenant_id))
            .order_by(OSAutomationRun.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "rule_id": int(row.rule_id) if row.rule_id is not None else None,
            "rule_name": row.rule_name,
            "event_type": row.event_type,
            "source_event_id": row.source_event_id,
            "status": row.status,
            "action_count": int(row.action_count or 0),
            "facts": _loads(row.facts_json, {}),
            "result": _loads(row.result_json, {}),
            "error": row.error,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        } for row in rows]

def list_ai_action_proposals(
    tenant_id: int,
    *,
    statuses: tuple[str, ...] = ("draft", "approval_required", "approved"),
    limit: int = 100,
) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = (
            db.query(OSAIActionProposal)
            .filter(
                OSAIActionProposal.tenant_id == int(tenant_id),
                OSAIActionProposal.status.in_(list(statuses)),
            )
            .order_by(OSAIActionProposal.created_at.desc(), OSAIActionProposal.id.desc())
            .limit(max(1, min(int(limit), 500)))
            .all()
        )
        return [{
            "id": int(row.id),
            "proposal_key": row.proposal_key,
            "source": row.source,
            "title": row.title,
            "summary": row.summary,
            "action_type": row.action_type,
            "payload": _loads(row.payload_json, {}),
            "evidence": _loads(row.evidence_json, {}),
            "risk_level": row.risk_level,
            "status": row.status,
            "created_at": row.created_at,
        } for row in rows]


def create_ai_action_proposal(
    *,
    tenant_id: int,
    proposal_key: str,
    source: str,
    title: str,
    summary: str,
    action_type: str,
    payload: dict[str, Any],
    evidence: dict[str, Any] | None = None,
    risk_level: str = "medium",
    status: str = "approval_required",
) -> dict[str, Any]:
    """Create or reuse one durable AI/agent action proposal.

    Proposals are plans only. They never execute marketplace/supplier mutations.
    """
    ensure_os_schema()
    allowed_statuses = {
        "draft", "approval_required", "approved", "executed", "dismissed", "expired"
    }
    normalized_status = str(status or "approval_required")
    if normalized_status not in allowed_statuses:
        raise ValueError(f"지원하지 않는 proposal status: {normalized_status}")

    key = str(proposal_key or "").strip()
    if not key:
        raise ValueError("proposal_key is required")

    with get_db() as db:
        row = db.query(OSAIActionProposal).filter(
            OSAIActionProposal.tenant_id == int(tenant_id),
            OSAIActionProposal.proposal_key == key,
        ).first()
        if row is None:
            row = OSAIActionProposal(
                tenant_id=int(tenant_id),
                proposal_key=key[:200],
                source=str(source or "agent")[:80],
                title=str(title or "")[:240],
                summary=str(summary or ""),
                action_type=str(action_type or "")[:120],
                payload_json=_dumps(payload or {}),
                evidence_json=_dumps(evidence or {}),
                risk_level=str(risk_level or "medium")[:30],
                status=normalized_status,
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        result = {
            "id": int(row.id),
            "proposal_key": row.proposal_key,
            "source": row.source,
            "title": row.title,
            "summary": row.summary,
            "action_type": row.action_type,
            "payload": _loads(row.payload_json, {}),
            "evidence": _loads(row.evidence_json, {}),
            "risk_level": row.risk_level,
            "status": row.status,
            "created_at": row.created_at,
        }

    if result["status"] == "approval_required":
        from app.os.proposal_approval import SUPPORTED_PROPOSAL_ACTIONS, ensure_proposal_approval
        if result["action_type"] in SUPPORTED_PROPOSAL_ACTIONS:
            try:
                approval = ensure_proposal_approval(
                    tenant_id=int(tenant_id),
                    proposal_id=int(result["id"]),
                    requested_by=str(source or "agent"),
                )
                result["approval_id"] = int(approval["approval_id"])
                result["approval_status"] = str(approval["approval_status"])
            except Exception as exc:
                result["approval_error"] = f"{type(exc).__name__}: {exc}"
    return result
