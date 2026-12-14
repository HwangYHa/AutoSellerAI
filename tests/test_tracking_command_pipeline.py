from __future__ import annotations

import json
from uuid import uuid4

from app.db import get_db
from app.os.fulfillment_automation import _stage_marketplace_tracking_command
from app.os.models import (
    OSAuditEvent,
    OSApprovalRequest,
    OSFulfillment,
    OSOperationExecution,
    OSSalesOrder,
    OSSalesOrderItem,
)
from app.os.ports import MarketplaceMutationResult
from app.os.saas_models import OSOutboxEvent, OSStateTransitionEvent
from app.os.schema import ensure_os_schema
from app.os.tasks import _task_callable


class _MarketplaceAdapter:
    platform = "coupang"
    account_key = "default"

    def register_tracking(
        self,
        external_order_id: str,
        external_order_item_id: str,
        delivery_company: str,
        tracking_number: str,
    ) -> MarketplaceMutationResult:
        assert external_order_id
        assert external_order_item_id
        assert delivery_company == "CJGLS"
        assert tracking_number == "1234567890"
        return MarketplaceMutationResult(
            ok=True,
            raw={
                "external_order_id": external_order_id,
                "external_order_item_id": external_order_item_id,
                "tracking_number": tracking_number,
            },
        )


def _seed():
    ensure_os_schema()
    token = uuid4().hex
    with get_db() as db:
        order = OSSalesOrder(
            tenant_id=1,
            platform="coupang",
            account_key="default",
            external_order_id=f"ORDER-{token}",
            status="fulfilling",
            buyer_name="",
            receiver_name="",
            receiver_phone="",
            shipping_address="",
            shipping_message="",
        )
        db.add(order)
        db.flush()
        item = OSSalesOrderItem(
            order_id=int(order.id),
            external_item_id=f"ITEM-{token}",
            product_name="Tracking command product",
            quantity=1,
            unit_sale_price_krw=20000,
            status="ordered",
            exception_code="",
        )
        db.add(item)
        db.flush()
        fulfillment = OSFulfillment(
            order_item_id=int(item.id),
            supplier_code="pytest",
            supplier_order_id=f"SUP-{token}",
            status="shipping",
            quantity=1,
            supply_cost_krw=10000,
            shipping_cost_krw=3000,
            delivery_company="CJGLS",
            tracking_number="1234567890",
            invoice_registered=False,
        )
        db.add(fulfillment)
        db.commit()
        return int(order.id), int(item.id), int(fulfillment.id)


def _cleanup(order_id: int, item_id: int, fulfillment_id: int):
    with get_db() as db:
        approvals = db.query(OSApprovalRequest).filter(
            OSApprovalRequest.entity_type == "fulfillment",
            OSApprovalRequest.entity_id == str(fulfillment_id),
        ).all()
        approval_ids = [int(row.id) for row in approvals]

        for row in db.query(OSOperationExecution).filter(
            OSOperationExecution.approval_id.in_(approval_ids or [-1])
        ).all():
            db.delete(row)
        for row in db.query(OSAuditEvent).filter(
            OSAuditEvent.entity_id.in_(
                [str(fulfillment_id), *[str(x) for x in approval_ids]]
            )
        ).all():
            db.delete(row)
        for row in db.query(OSOutboxEvent).filter(
            OSOutboxEvent.aggregate_id.in_(
                [str(fulfillment_id), str(item_id), str(order_id)]
            )
        ).all():
            db.delete(row)
        for row in db.query(OSStateTransitionEvent).filter(
            OSStateTransitionEvent.entity_id.in_(
                [str(fulfillment_id), str(item_id), str(order_id)]
            )
        ).all():
            db.delete(row)
        for row in approvals:
            db.delete(row)
        fulfillment = db.get(OSFulfillment, fulfillment_id)
        if fulfillment:
            db.delete(fulfillment)
        item = db.get(OSSalesOrderItem, item_id)
        if item:
            db.delete(item)
        order = db.get(OSSalesOrder, order_id)
        if order:
            db.delete(order)
        db.commit()


def test_tracking_registration_uses_approval_outbox_adapter_and_finalization(monkeypatch):
    order_id, item_id, fulfillment_id = _seed()
    try:
        with get_db() as db:
            order = db.get(OSSalesOrder, order_id)
            item = db.get(OSSalesOrderItem, item_id)
            fulfillment = db.get(OSFulfillment, fulfillment_id)
            staged = _stage_marketplace_tracking_command(order, item, fulfillment)

        assert staged["ok"] is True
        approval_id = int(staged["approval_id"])
        outbox_id = int(staged["outbox_event_id"])

        with get_db() as db:
            approval = db.get(OSApprovalRequest, approval_id)
            event = db.get(OSOutboxEvent, outbox_id)
            assert approval.status == "approved"
            assert approval.action_type == "marketplace.tracking.register"
            assert event.status == "pending"
            payload = json.loads(event.payload_json)

        monkeypatch.setattr(
            "app.integrations.marketplaces.get_marketplace_adapter",
            lambda platform, account_key="default": _MarketplaceAdapter(),
        )
        payload["_command_event_type"] = "marketplace.tracking.register"
        payload["_outbox_event_id"] = outbox_id
        payload["_tenant_id"] = 1

        result = _task_callable("marketplace_command")(payload)
        assert result["ok"] is True
        assert result["event_type"] == "marketplace.tracking.register"
        assert result["finalization"]["invoice_registered"] is True
        assert result["finalization"]["fulfillment_status"] == "shipped"
        assert result["finalization"]["item_status"] == "shipped"
        assert result["finalization"]["order_status"] == "shipped"

        with get_db() as db:
            fulfillment = db.get(OSFulfillment, fulfillment_id)
            item = db.get(OSSalesOrderItem, item_id)
            order = db.get(OSSalesOrder, order_id)
            approval = db.get(OSApprovalRequest, approval_id)
            operation = db.query(OSOperationExecution).filter_by(
                approval_id=approval_id,
                action_type="marketplace.tracking.register",
            ).first()
            assert fulfillment.invoice_registered is True
            assert fulfillment.status == "shipped"
            assert item.status == "shipped"
            assert order.status == "shipped"
            assert approval.status == "consumed"
            assert operation is not None
            assert operation.status == "succeeded"

            tenant_ids = {
                int(row.tenant_id)
                for row in db.query(OSStateTransitionEvent).filter(
                    OSStateTransitionEvent.entity_id.in_(
                        [str(fulfillment_id), str(item_id), str(order_id)]
                    )
                ).all()
            }
            assert tenant_ids == {1}
    finally:
        _cleanup(order_id, item_id, fulfillment_id)
