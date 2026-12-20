"""Persistent Seller OS background task queue.

The DB journal is the durable business-facing task state. Redis/RQ owns execution.
Task state writes are rebuilt/retried on transient SQLite contention so a completed
RQ job is not left permanently marked as running.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Callable
from uuid import uuid4

from redis import Redis
from rq import Queue, get_current_job
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import get_db
from app.observability import capture_exception, current_request_id
from app.os.models import OSBackgroundTask
from app.os.schema import ensure_os_schema
from app.sqlite_runtime import retry_sqlite_write

class OrderSyncFailed(RuntimeError):
    def __init__(self, message: str, result: dict[str, Any]):
        super().__init__(message)
        self.result = result


TASK_TIMEOUT_SECONDS: dict[str, int] = {
    "legacy_bridge": 1800,
    "catalog_sync": 3600,
    "supplier_offer_sync": 3600,
    "supplier_auto_match": 3600,
    "seo_audit": 7200,
    "order_sync": 5400,
    "fulfillment_cycle": 1800,
    "claim_sync": 1800,
    "inquiry_sync": 1800,
    "settlement_sync": 3600,
    "inventory_automation": 1800,
    "payment_sync": 1800,
    "data_reconcile": 3600,
    "pricing_watch": 7200,
    "image_repair": 7200,
    "listing_publish": 1800,
    "supplier_order": 1800,
    "supplier_offer_switch": 600,
    "paid_ai_generation": 7200,
    "automation_event": 600,
}
RQ_RESULT_TTL_SECONDS = 24 * 60 * 60
RQ_FAILURE_TTL_SECONDS = 7 * 24 * 60 * 60

QUEUE_MARKETPLACE_SYNC = "marketplace.sync"
QUEUE_ORDER_COLLECT = "order.collect"
QUEUE_PROCUREMENT = "procurement"
QUEUE_FULFILLMENT = "fulfillment"
QUEUE_INVENTORY = "inventory"
QUEUE_PRICING = "pricing"
QUEUE_SETTLEMENT = "settlement"
QUEUE_NOTIFICATION = "notification"
QUEUE_DANGEROUS = "dangerous"

COMMERCE_QUEUE_NAMES = (
    QUEUE_MARKETPLACE_SYNC,
    QUEUE_ORDER_COLLECT,
    QUEUE_PROCUREMENT,
    QUEUE_FULFILLMENT,
    QUEUE_INVENTORY,
    QUEUE_PRICING,
    QUEUE_SETTLEMENT,
    QUEUE_NOTIFICATION,
    QUEUE_DANGEROUS,
    "image",
    "threads",
    "sync",
    "automation",
)

DANGEROUS_TASK_TYPES = frozenset({
    "listing_publish",
    "supplier_order",
    "supplier_offer_switch",
    "marketplace_command",
    "paid_ai_generation",
})

TASK_DEFAULT_QUEUES: dict[str, str] = {
    "legacy_bridge": QUEUE_MARKETPLACE_SYNC,
    "catalog_sync": QUEUE_MARKETPLACE_SYNC,
    "supplier_offer_sync": QUEUE_PROCUREMENT,
    "supplier_auto_match": QUEUE_PROCUREMENT,
    "seo_audit": QUEUE_MARKETPLACE_SYNC,
    "order_sync": QUEUE_ORDER_COLLECT,
    "claim_sync": QUEUE_MARKETPLACE_SYNC,
    "inquiry_sync": QUEUE_MARKETPLACE_SYNC,
    "settlement_sync": QUEUE_SETTLEMENT,
    "inventory_automation": QUEUE_INVENTORY,
    "payment_sync": QUEUE_PROCUREMENT,
    "fulfillment_cycle": QUEUE_FULFILLMENT,
    "pricing_watch": QUEUE_PRICING,
    "data_reconcile": QUEUE_MARKETPLACE_SYNC,
    "image_repair": "image",
    "listing_publish": QUEUE_DANGEROUS,
    "supplier_order": QUEUE_DANGEROUS,
    "supplier_offer_switch": QUEUE_DANGEROUS,
    "marketplace_command": QUEUE_DANGEROUS,
    "paid_ai_generation": QUEUE_DANGEROUS,
    "automation_event": "automation",
}


def queue_for_task(task_type: str, requested: str = "auto") -> str:
    task_type = str(task_type)
    if task_type in DANGEROUS_TASK_TYPES:
        return QUEUE_DANGEROUS
    requested = str(requested or "auto").strip()
    if requested and requested != "auto":
        return requested
    return TASK_DEFAULT_QUEUES.get(task_type, "automation")



def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _loads(value: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    except Exception:
        return {}


def _with_task_meta(result: Any, **meta: Any) -> dict[str, Any]:
    if isinstance(result, dict):
        payload = dict(result)
    else:
        payload = {"value": result}
    current = payload.get("_task_meta")
    metadata = dict(current) if isinstance(current, dict) else {}
    metadata.update(meta)
    payload["_task_meta"] = metadata
    return payload


def _redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_connect_timeout=3, socket_timeout=5)


def _queue(name: str) -> Queue:
    return Queue(name, connection=_redis(), default_timeout=3600)


def _task_timeout(task_type: str) -> int:
    return int(TASK_TIMEOUT_SECONDS.get(task_type, 3600))


def _task_callable(task_type: str) -> Callable[[dict[str, Any]], Any]:
    if task_type == "paid_ai_generation":
        def paid_ai_generation(payload: dict[str, Any]) -> Any:
            from app.os.paid_ai import execute_paid_image_generation
            approval_id = int(payload.get("approval_id") or 0)
            tenant_id = int(payload.get("_tenant_id") or payload.get("tenant_id") or 1)
            if approval_id <= 0:
                raise ValueError("paid_ai_generation 작업에는 approval_id가 필요합니다.")
            return execute_paid_image_generation(
                approval_id,
                tenant_id=tenant_id,
                actor="seller-dangerous-worker",
            )
        return paid_ai_generation

    if task_type == "automation_event":
        def automation_event(payload: dict[str, Any]) -> Any:
            from app.os.automation_engine import process_automation_event
            event_type = str(payload.get("workflow_event_type") or "").strip()
            if not event_type:
                raise ValueError("automation_event 작업에는 workflow_event_type이 필요합니다.")
            facts = payload.get("facts") if isinstance(payload.get("facts"), dict) else {}
            tenant_id = int(payload.get("tenant_id") or 1)
            return process_automation_event(
                tenant_id=tenant_id,
                event_type=event_type,
                facts=facts,
                source_event_id=str(payload.get("_outbox_event_id") or ""),
            )
        return automation_event

    if task_type == "legacy_bridge":
        from app.os.bridge import migrate_legacy_to_os
        return lambda payload: migrate_legacy_to_os()

    if task_type == "catalog_sync":
        def sync_catalogs(payload: dict[str, Any]) -> Any:
            from app.sync.catalog_sync import sync_coupang_catalog, sync_smartstore_catalog
            result: dict[str, Any] = {}
            requested = payload.get("platforms") or ["coupang", "smartstore"]
            if "coupang" in requested:
                result["coupang"] = sync_coupang_catalog()
            if "smartstore" in requested:
                result["smartstore"] = sync_smartstore_catalog()
            from app.os.bridge import migrate_legacy_to_os
            result["bridge"] = migrate_legacy_to_os()
            return result
        return sync_catalogs

    if task_type == "supplier_auto_match":
        def supplier_auto_match(payload: dict[str, Any]) -> Any:
            from app.os.supplier_auto_match import scan_unmapped_products
            return scan_unmapped_products(
                tenant_id=max(1, int(payload.get("tenant_id", 1))),
                limit=max(1, min(int(payload.get("limit", 10)), 25)),
                start_after=payload.get("start_after"),
                dry_run=bool(payload.get("dry_run", True)),
                selected_suppliers=payload.get("supplier_codes"),
                candidates_per_supplier=max(1, min(int(payload.get("candidates_per_supplier", 5)), 10)),
            )
        return supplier_auto_match
    if task_type == "supplier_offer_sync":
        def supplier_offer_sync(payload: dict[str, Any]) -> Any:
            from app.os.supplier_failover import evaluate_supplier_failover
            from app.os.supplier_sync import sync_linked_supplier_offers
            tenant_id = int(payload.get("tenant_id") or 1)
            raw_codes = payload.get("supplier_codes")
            supplier_codes = (
                [str(x) for x in raw_codes]
                if isinstance(raw_codes, list)
                else None
            )
            sync_result = sync_linked_supplier_offers(
                tenant_id=tenant_id,
                supplier_codes=supplier_codes,
                limit=max(1, int(payload.get("limit", 500))),
                source=str(payload.get("source") or "manual"),
            )
            failover = evaluate_supplier_failover(
                tenant_id=tenant_id,
                create_proposals=bool(payload.get("create_failover_proposals", True)),
                limit=max(1, int(payload.get("failover_limit", 500))),
            )
            return {"supplier_sync": sync_result, "failover": failover}
        return supplier_offer_sync

    if task_type == "seo_audit":
        def seo_audit(payload: dict[str, Any]) -> Any:
            from app.os.seo_console import run_seo_audit
            tenant_id = int(payload.get("tenant_id") or 1)
            raw_ids = payload.get("os_product_ids")
            product_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) else None
            platforms = payload.get("platforms") or ["coupang", "smartstore"]
            return run_seo_audit(
                tenant_id,
                os_product_ids=product_ids,
                platforms=platforms,
                deep=bool(payload.get("deep", True)),
            )
        return seo_audit

    if task_type == "order_sync":
        def sync_orders(payload: dict[str, Any]) -> Any:
            from app.os.bridge import sync_legacy_orders_to_os
            from app.os.connections import configured_order_channels
            from app.os.order_mapping import reconcile_order_item_mappings
            from app.pipeline import MarketplaceOrderCollectionError, collect_platform_orders
            from app.services.data_graph import reconcile_data_graph

            tenant_id = int(payload.get("tenant_id") or 1)
            hours = max(1, int(payload.get("hours", 24)))
            channels = payload["channels"] if "channels" in payload else configured_order_channels()
            if not channels:
                raise OrderSyncFailed("쿠팡 또는 스마트스토어 주문 API를 먼저 설정하세요.", {})

            result: dict[str, Any] = {}
            errors = []
            try:
                result["orders"] = collect_platform_orders(hours_back=hours, raise_on_error=True, channels=channels)
            except MarketplaceOrderCollectionError as exc:
                result["orders"] = exc.result
                errors.append(str(exc))
            except Exception as exc:
                # Previously staged data is still available to the order bridge.
                capture_exception(exc, tags={"phase": "collect_orders"})
                errors.append("판매채널 주문 목록 수집을 완료하지 못했습니다.")

            try:
                result["bridge"] = sync_legacy_orders_to_os()
            except Exception as exc:
                errors.append("주문 원장 저장에 실패했습니다. 주문 동기화 작업을 확인하세요.")
                raise OrderSyncFailed(" / ".join(errors), result) from exc

            try:
                # Commit the order ledger first so unrelated catalog rows cannot
                # roll it back. Reapply links only if graph reconciliation found new ones.
                result["legacy_graph"] = reconcile_data_graph(fetch_remote_identities=False)
                if result["legacy_graph"].get("platform_orders_linked"):
                    sync_legacy_orders_to_os()
                result["mapping"] = reconcile_order_item_mappings(
                    tenant_id=tenant_id,
                    limit=max(1, int(payload.get("mapping_limit", 1000))),
                )
            except Exception as exc:
                errors.append("주문은 원장에 저장됐습니다. 일부 상품·공급처 연결을 완료하지 못했습니다.")
                raise OrderSyncFailed(" / ".join(errors), result) from exc

            if errors:
                raise OrderSyncFailed(" / ".join(errors), result)
            return result
        return sync_orders

    if task_type == "fulfillment_cycle":
        def fulfillment_cycle(payload: dict[str, Any]) -> Any:
            from app.os.fulfillment_automation import run_fulfillment_cycle
            limit = payload.get("limit")
            return run_fulfillment_cycle(limit=int(limit) if limit else None)
        return fulfillment_cycle

    if task_type == "claim_sync":
        from app.os.commerce_automation import sync_claims
        return lambda payload: sync_claims(
            hours_back=max(1, int(payload.get("hours", 24))),
            tenant_id=int(payload.get("tenant_id") or 1),
        )

    if task_type == "inquiry_sync":
        from app.os.commerce_automation import sync_inquiries
        return lambda payload: sync_inquiries()

    if task_type == "settlement_sync":
        def settlement_sync(payload: dict[str, Any]) -> Any:
            from app.os.commerce_automation import sync_settlements
            from app.os.learning import refresh_profit_learning_signals
            tenant_id = int(payload.get("tenant_id") or 1)
            settlement = sync_settlements(days=max(1, int(payload.get("days", 7))))
            learning = refresh_profit_learning_signals(tenant_id=tenant_id)
            return {"settlement": settlement, "learning": learning}
        return settlement_sync

    if task_type == "inventory_automation":
        from app.os.commerce_automation import run_inventory_automation
        return lambda payload: run_inventory_automation(confirmations_required=max(2, int(payload.get("confirmations", 2))))

    if task_type == "payment_sync":
        from app.os.payment_orchestrator import sync_payment_sessions
        return lambda payload: sync_payment_sessions(limit=max(1, int(payload.get("limit", 100))))

    if task_type == "pricing_watch":
        def pricing_watch(payload: dict[str, Any]) -> Any:
            from app.pricing.watch import run_pricing_watch
            return run_pricing_watch(
                max_supplier_items=max(1, int(payload.get("max_supplier_items", 500))),
                live=bool(payload.get("live", True)),
            )
        return pricing_watch

    if task_type == "data_reconcile":
        def reconcile(payload: dict[str, Any]) -> Any:
            from app.os.bridge import migrate_legacy_to_os
            from app.os.order_mapping import reconcile_order_item_mappings
            from app.services.data_graph import reconcile_data_graph

            tenant_id = int(payload.get("tenant_id") or 1)
            graph = reconcile_data_graph(fetch_remote_identities=bool(payload.get("remote", False)))
            bridge = migrate_legacy_to_os()
            mapping = reconcile_order_item_mappings(
                tenant_id=tenant_id,
                limit=max(1, int(payload.get("mapping_limit", 2000))),
            )
            return {"legacy_graph": graph, "bridge": bridge, "mapping": mapping}
        return reconcile

    if task_type == "image_repair":
        def image_repair(payload: dict[str, Any]) -> Any:
            from app.services.image_maintenance import refresh_supplier_images_responsive, repair_all_product_images_responsive
            include_marketplaces = bool(payload.get("include_marketplaces", True))
            if "limit" in payload and not include_marketplaces:
                return refresh_supplier_images_responsive(limit=max(1, int(payload.get("limit", 300))))
            return repair_all_product_images_responsive(include_marketplaces=include_marketplaces)
        return image_repair

    if task_type == "listing_publish":
        def publish_listing(payload: dict[str, Any]) -> Any:
            approval_id = int(payload.get("approval_id") or 0)
            if approval_id <= 0:
                raise ValueError("listing_publish 작업에는 approval_id가 필요합니다.")
            from app.os.listing_executor_v2 import execute_listing_publish_v2
            result = execute_listing_publish_v2(approval_id, actor="worker")
            if not result.get("ok"):
                raise RuntimeError(result.get("error") or "승인된 상품등록 실행 실패")
            return result
        return publish_listing

    if task_type == "marketplace_command":
        def execute_marketplace_command(payload: dict[str, Any]) -> Any:
            from app.integrations.marketplaces import get_marketplace_adapter
            from app.os.approvals import execute_idempotent
            from app.os.proposal_approval import mark_proposal_executed

            event_type = str(payload.get("_command_event_type") or "")
            approval_id = int(payload.get("approval_id") or 0)
            tenant_id = int(payload.get("_tenant_id") or 1)
            if approval_id <= 0:
                raise ValueError("marketplace_command 작업에는 approval_id가 필요합니다.")

            command_payload = {
                key: value
                for key, value in payload.items()
                if key not in {
                    "approval_id",
                    "_tenant_id",
                    "_command_event_type",
                    "_outbox_event_id",
                    "_correlation_id",
                }
            }
            platform = str(command_payload.get("platform") or "").lower()
            account_key = str(command_payload.get("account_key") or "default")
            external_product_id = str(command_payload.get("external_product_id") or "")
            adapter = get_marketplace_adapter(platform, account_key=account_key)

            def mutate() -> dict[str, Any]:
                if event_type == "marketplace.price.update":
                    result = adapter.update_price(
                        external_product_id,
                        int(command_payload.get("price_krw") or 0),
                    )
                elif event_type == "marketplace.stock.update":
                    result = adapter.update_stock(
                        external_product_id,
                        int(command_payload.get("quantity") or 0),
                        external_item_id=str(command_payload.get("external_item_id") or ""),
                    )
                elif event_type == "marketplace.tracking.register":
                    result = adapter.register_tracking(
                        str(command_payload.get("external_order_id") or ""),
                        str(command_payload.get("external_order_item_id") or ""),
                        str(command_payload.get("delivery_company") or ""),
                        str(command_payload.get("tracking_number") or ""),
                    )
                else:
                    raise ValueError(f"지원하지 않는 marketplace command: {event_type}")

                if not result.ok:
                    raise RuntimeError(result.error or f"{event_type} 실행 실패")
                return {
                    "platform": platform,
                    "event_type": event_type,
                    "canonical_product_id": result.canonical_product_id,
                    "raw": result.raw,
                }

            entity_id = str(
                command_payload.get("listing_id")
                or command_payload.get("external_product_id")
                or command_payload.get("external_order_item_id")
                or approval_id
            )
            execution = execute_idempotent(
                tenant_id=tenant_id,
                action_type=event_type,
                entity_type="marketplace_command",
                entity_id=entity_id,
                payload=command_payload,
                executor=mutate,
                approval_id=approval_id,
                require_approval=True,
                actor="worker",
                correlation_id=str(payload.get("_correlation_id") or ""),
            )
            if not execution.get("ok"):
                raise RuntimeError(execution.get("error") or f"{event_type} 승인 실행 실패")

            finalization = None
            if event_type == "marketplace.tracking.register":
                fulfillment_id = int(command_payload.get("fulfillment_id") or 0)
                if fulfillment_id > 0:
                    from app.os.fulfillment_automation import finalize_marketplace_tracking_registration
                    finalization = finalize_marketplace_tracking_registration(
                        tenant_id=tenant_id,
                        fulfillment_id=fulfillment_id,
                        operation_id=int(execution.get("operation_id") or 0) or None,
                        actor="worker",
                    )
            elif event_type == "marketplace.stock.update":
                product_id = int(command_payload.get("product_id") or 0)
                listing_id = int(command_payload.get("listing_id") or 0)
                inventory_action = str(command_payload.get("inventory_action") or "")
                if product_id > 0 and listing_id > 0 and inventory_action:
                    from app.os.inventory_ops_service import finalize_inventory_stock_update
                    finalization = finalize_inventory_stock_update(
                        tenant_id=tenant_id,
                        product_id=product_id,
                        listing_id=listing_id,
                        inventory_action=inventory_action,
                        observed_stock=(
                            int(command_payload["observed_stock"])
                            if command_payload.get("observed_stock") is not None
                            else None
                        ),
                        actor="worker",
                    )

            mark_proposal_executed(
                tenant_id=tenant_id,
                approval_id=approval_id,
            )
            return {
                "ok": True,
                "platform": platform,
                "event_type": event_type,
                "operation_id": execution.get("operation_id"),
                "reused": bool(execution.get("reused")),
                "response": execution.get("response") or {},
                "finalization": finalization,
            }
        return execute_marketplace_command

    if task_type == "supplier_offer_switch":
        def switch_supplier_offer(payload: dict[str, Any]) -> Any:
            approval_id = int(payload.get("approval_id") or 0)
            tenant_id = int(payload.get("_tenant_id") or 1)
            if approval_id <= 0:
                raise ValueError("supplier_offer_switch 작업에는 approval_id가 필요합니다.")

            from app.os.approvals import execute_idempotent
            from app.os.models import OSApprovalRequest
            from app.os.proposal_approval import mark_proposal_executed
            from app.os.supplier_failover import execute_supplier_offer_switch

            with get_db() as db:
                approval = db.query(OSApprovalRequest).filter(
                    OSApprovalRequest.id == approval_id,
                    OSApprovalRequest.tenant_id == tenant_id,
                ).first()
                if approval is None:
                    raise LookupError("공급처 전환 승인 요청을 찾을 수 없습니다.")
                command_payload = _loads(approval.payload_json)

            listing_variant_id = int(command_payload.get("listing_variant_id") or 0)
            from_offer_id = int(command_payload.get("from_offer_id") or 0)
            to_offer_id = int(command_payload.get("to_offer_id") or 0)

            execution = execute_idempotent(
                tenant_id=tenant_id,
                action_type="supplier.offer.switch",
                entity_type="listing_variant",
                entity_id=listing_variant_id,
                payload=command_payload,
                executor=lambda: execute_supplier_offer_switch(
                    tenant_id=tenant_id,
                    listing_variant_id=listing_variant_id,
                    from_offer_id=from_offer_id,
                    to_offer_id=to_offer_id,
                ),
                approval_id=approval_id,
                require_approval=True,
                actor="worker",
                correlation_id=str(payload.get("_correlation_id") or ""),
            )
            if not execution.get("ok"):
                raise RuntimeError(execution.get("error") or "공급처 전환 실행 실패")
            mark_proposal_executed(tenant_id=tenant_id, approval_id=approval_id)
            return execution
        return switch_supplier_offer

    if task_type == "supplier_order":
        def create_supplier_order(payload: dict[str, Any]) -> Any:
            approval_id = int(payload.get("approval_id") or 0)
            if approval_id <= 0:
                raise ValueError("supplier_order 작업에는 approval_id가 필요합니다.")
            from app.os.fulfillment_executor import execute_supplier_order
            result = execute_supplier_order(approval_id, actor="worker")
            if not result.get("ok"):
                raise RuntimeError(result.get("error") or "승인된 공급처 발주 실행 실패")
            return result
        return create_supplier_order

    raise ValueError(f"지원하지 않는 task_type: {task_type}")


def _persist_state(task_id: int, updater: Callable[[OSBackgroundTask], None]) -> bool:
    def operation() -> bool:
        ensure_os_schema()
        with get_db() as db:
            row = db.query(OSBackgroundTask).filter_by(id=int(task_id)).first()
            if not row:
                return False
            updater(row)
            db.commit()
            return True
    return retry_sqlite_write(operation, attempts=6)


def run_task(task_id: int) -> dict[str, Any]:
    ensure_os_schema()
    with get_db() as db:
        row = db.query(OSBackgroundTask).filter_by(id=int(task_id)).first()
        if not row:
            return {"ok": False, "error": "작업 레코드 없음"}
        if row.status == "succeeded":
            return {"ok": True, "reused": True, "result": _loads(row.result_json)}
        payload = _loads(row.payload_json)
        task_type = row.task_type

    job = get_current_job()
    rq_job_id = job.id if job else f"os-task-{task_id}"

    def mark_running(row: OSBackgroundTask) -> None:
        row.status = "running"
        row.progress_pct = max(1, row.progress_pct or 0)
        row.started_at = row.started_at or datetime.utcnow()
        row.finished_at = None
        row.error = ""
        current = _loads(row.result_json)
        row.result_json = _dumps(_with_task_meta(current, rq_job_id=rq_job_id, worker_started_at=datetime.utcnow().isoformat()))

    _persist_state(task_id, mark_running)
    try:
        result = _task_callable(task_type)(payload)
    except Exception as exc:
        def mark_failed(row: OSBackgroundTask) -> None:
            row.status = "failed"
            if isinstance(exc, OrderSyncFailed):
                row.error = str(exc)[:4000]
                current = {**_loads(row.result_json), **exc.result, "order_sync_message": row.error}
            else:
                row.error = (
                    "데이터베이스 작업에 실패했습니다."
                    if isinstance(exc, SQLAlchemyError)
                    else f"{type(exc).__name__}: {exc}"[:4000]
                )
                current = _loads(row.result_json)
            row.finished_at = datetime.utcnow()
            row.result_json = _dumps(_with_task_meta(current, rq_job_id=rq_job_id, worker_finished_at=row.finished_at.isoformat()))
        _persist_state(task_id, mark_failed)
        capture_exception(
            exc,
            service_name="autoseller-worker",
            tags={
                "task_id": task_id,
                "task_type": task_type,
                "rq_job_id": rq_job_id,
            },
        )
        raise

    def mark_succeeded(row: OSBackgroundTask) -> None:
        row.status = "succeeded"
        row.progress_pct = 100
        row.error = ""
        row.finished_at = datetime.utcnow()
        row.result_json = _dumps(_with_task_meta(result, rq_job_id=rq_job_id, worker_finished_at=row.finished_at.isoformat()))

    _persist_state(task_id, mark_succeeded)
    return {"ok": True, "result": result}


def enqueue_task(task_type: str, payload: dict[str, Any] | None = None, *, queue_name: str = "auto", dedupe_key: str = "") -> dict[str, Any]:
    ensure_os_schema(); payload = payload or {}
    queue_name = queue_for_task(task_type, queue_name)
    correlation_id = str(
        payload.get("_correlation_id")
        or current_request_id()
        or ""
    )

    def create_journal_row() -> dict[str, Any]:
        with get_db() as db:
            if task_type in {"order_sync", "supplier_auto_match"} and payload.get("source") in {"auto", "manual"}:
                if db.get_bind().dialect.name == "postgresql":
                    db.execute(text("SELECT pg_advisory_xact_lock(713402111)"))
                elif db.get_bind().dialect.name == "sqlite":
                    db.execute(text("BEGIN IMMEDIATE"))
                pending = db.query(OSBackgroundTask).filter(
                    OSBackgroundTask.task_type == task_type,
                    OSBackgroundTask.status.in_(["queued", "running"]),
                )
                if payload["source"] == "manual":
                    pending = pending.filter(OSBackgroundTask.dedupe_key == dedupe_key)
                active = pending.order_by(OSBackgroundTask.id.desc()).first()
                if active:
                    return {"reused": True, "task_id": active.id, "status": active.status}
                # Finished console jobs never prevent the next sync.
            elif dedupe_key:
                existing = db.query(OSBackgroundTask).filter(
                    OSBackgroundTask.task_type == task_type,
                    OSBackgroundTask.dedupe_key == dedupe_key,
                    OSBackgroundTask.status.in_(["queued", "running"] if dedupe_key.startswith("scheduled:") else ["queued", "running", "succeeded"]),
                ).order_by(OSBackgroundTask.id.desc()).first()
                if existing:
                    return {"reused": True, "task_id": existing.id, "status": existing.status}
            row = OSBackgroundTask(task_key=uuid4().hex, task_type=task_type, correlation_id=correlation_id, queue_name=queue_name, dedupe_key=dedupe_key, status="queued", payload_json=_dumps(payload), result_json="{}")
            db.add(row); db.commit(); db.refresh(row)
            return {"reused": False, "task_id": row.id, "status": row.status}

    journal = retry_sqlite_write(create_journal_row, attempts=6)
    task_id = int(journal["task_id"])
    if journal["reused"]:
        return {"ok": True, "task_id": task_id, "status": journal["status"], "reused": True}

    job_id = f"os-task-{task_id}"
    try:
        redis = _redis(); redis.ping()
        job = _queue(queue_name).enqueue(
            "app.os.tasks.run_task", task_id, job_id=job_id,
            job_timeout=_task_timeout(task_type), result_ttl=RQ_RESULT_TTL_SECONDS, failure_ttl=RQ_FAILURE_TTL_SECONDS,
        )
        def mark_enqueued(row: OSBackgroundTask) -> None:
            current = _loads(row.result_json)
            row.result_json = _dumps(_with_task_meta(current, rq_job_id=job.id, rq_timeout_seconds=_task_timeout(task_type), rq_result_ttl_seconds=RQ_RESULT_TTL_SECONDS, enqueued_at=datetime.utcnow().isoformat()))
        _persist_state(task_id, mark_enqueued)
        return {"ok": True, "task_id": task_id, "rq_job_id": job.id, "status": "queued", "reused": False}
    except Exception as exc:
        def mark_enqueue_failed(row: OSBackgroundTask) -> None:
            row.status = "failed"; row.error = f"Redis/RQ enqueue 실패: {exc}"[:4000]; row.finished_at = datetime.utcnow()
        _persist_state(task_id, mark_enqueue_failed)
        capture_exception(
            exc,
            service_name="autoseller-api",
            tags={
                "task_id": task_id,
                "task_type": task_type,
                "queue_name": queue_name,
                "phase": "enqueue",
            },
        )
        return {"ok": False, "task_id": task_id, "status": "failed", "error": f"백그라운드 작업 큐 연결 실패: {exc}"}


def get_task(task_id: int | None) -> dict[str, Any] | None:
    if not task_id: return None
    ensure_os_schema()
    with get_db() as db:
        row = db.query(OSBackgroundTask).filter_by(id=int(task_id)).first()
        if not row: return None
        return {"id": row.id, "task_type": row.task_type, "queue_name": row.queue_name, "status": row.status, "progress_pct": row.progress_pct, "result": _loads(row.result_json), "error": row.error, "created_at": row.created_at, "started_at": row.started_at, "finished_at": row.finished_at}


def list_tasks(limit: int = 50) -> list[dict[str, Any]]:
    ensure_os_schema()
    with get_db() as db:
        rows = db.query(OSBackgroundTask).order_by(OSBackgroundTask.id.desc()).limit(max(1, int(limit))).all()
        return [{"id": x.id, "type": x.task_type, "queue": x.queue_name, "status": x.status, "progress": x.progress_pct, "error": x.error, "created_at": x.created_at} for x in rows]
