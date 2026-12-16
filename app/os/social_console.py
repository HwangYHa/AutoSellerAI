"""Read model and safe local controls for the Next.js Threads console."""
from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select

from app.db import Product, get_db
from app.social.threads.auth import credential_status
from app.social.threads.growth_models import (
    OrderAttribution,
    ScheduledSocialPost,
    SocialContentDraft,
    TrackingClick,
    TrackingLink,
)
from app.social.threads.models import ThreadsAutomationRule, ThreadsComment, ThreadsPost
from app.social.threads.tracking import attribution_summary


def _product_names(ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    with get_db() as db:
        rows = list(db.scalars(select(Product).where(Product.id.in_(sorted(ids)))).all())
        return {int(row.id): str(row.name or f"상품 #{row.id}") for row in rows}


def social_console_board(limit: int = 100) -> dict[str, Any]:
    limit = max(10, min(int(limit), 300))
    with get_db() as db:
        posts = list(db.scalars(select(ThreadsPost).order_by(desc(ThreadsPost.published_at)).limit(limit)).all())
        comments = list(db.scalars(select(ThreadsComment).order_by(desc(ThreadsComment.received_at)).limit(limit)).all())
        drafts = list(db.scalars(select(SocialContentDraft).order_by(desc(SocialContentDraft.created_at)).limit(limit)).all())
        schedules = list(db.scalars(select(ScheduledSocialPost).order_by(desc(ScheduledSocialPost.scheduled_at)).limit(limit)).all())
        rules = list(db.scalars(select(ThreadsAutomationRule).order_by(ThreadsAutomationRule.priority, ThreadsAutomationRule.id).limit(limit)).all())
        links = list(db.scalars(select(TrackingLink).order_by(desc(TrackingLink.created_at)).limit(limit)).all())
        attributions = list(db.scalars(select(OrderAttribution).order_by(desc(OrderAttribution.attributed_at)).limit(limit)).all())
        clicks = list(db.scalars(select(TrackingClick).order_by(desc(TrackingClick.clicked_at)).limit(2000)).all())

    product_ids = {
        int(value)
        for value in [
            *[row.product_id for row in posts],
            *[row.product_id for row in drafts],
            *[row.product_id for row in schedules],
            *[row.product_id for row in links],
            *[row.product_id for row in attributions],
        ]
        if value
    }
    names = _product_names(product_ids)
    hot_comments = [row for row in comments if float(row.purchase_intent_score or 0) >= 0.7]
    human_comments = [row for row in comments if bool(row.requires_human)]
    attr = attribution_summary()

    return {
        "ok": True,
        "credential": credential_status(),
        "metrics": {
            "posts": len(posts),
            "comments": len(comments),
            "hot_leads": len(hot_comments),
            "human_required": len(human_comments),
            "drafts": len(drafts),
            "scheduled": sum(1 for row in schedules if row.status in {"scheduled", "publishing"}),
            "tracking_links": len(links),
            "clicks": len(clicks),
            "attributed_orders": int(attr.get("attributed_orders") or 0),
            "attributed_revenue": float(attr.get("attributed_revenue") or 0),
            "avg_confidence": float(attr.get("avg_confidence") or 0),
        },
        "posts": [
            {
                "id": row.id,
                "threads_post_id": row.threads_post_id,
                "product_id": row.product_id,
                "product_name": names.get(int(row.product_id or 0), ""),
                "campaign_key": row.campaign_key,
                "content": row.content,
                "cta_keyword": row.cta_keyword,
                "status": row.status,
                "published_at": row.published_at,
            }
            for row in posts
        ],
        "comments": [
            {
                "id": row.id,
                "username": row.author_username,
                "text": row.comment_text,
                "intent": row.intent,
                "purchase_intent": float(row.purchase_intent_score or 0),
                "sentiment": row.sentiment,
                "requires_human": bool(row.requires_human),
                "processed": bool(row.processed),
                "received_at": row.received_at,
            }
            for row in comments
        ],
        "drafts": [
            {
                "id": row.id,
                "product_id": row.product_id,
                "product_name": names.get(int(row.product_id or 0), ""),
                "angle": row.angle,
                "body": row.body,
                "cta_keyword": row.cta_keyword,
                "target_platform": row.target_platform,
                "score": float(row.score or 0),
                "status": row.status,
                "created_at": row.created_at,
            }
            for row in drafts
        ],
        "schedules": [
            {
                "id": row.id,
                "product_id": row.product_id,
                "product_name": names.get(int(row.product_id or 0), ""),
                "campaign_key": row.campaign_key,
                "content": row.content,
                "media_type": row.media_type,
                "scheduled_at": row.scheduled_at,
                "status": row.status,
                "error": row.error,
            }
            for row in schedules
        ],
        "rules": [
            {
                "id": row.id,
                "keyword": row.keyword,
                "reply_template": row.reply_template,
                "product_id": row.product_id,
                "enabled": bool(row.enabled),
                "priority": row.priority,
                "created_at": row.created_at,
            }
            for row in rules
        ],
        "attributions": [
            {
                "id": row.id,
                "platform": row.platform,
                "platform_order_id": row.platform_order_id,
                "product_id": row.product_id,
                "product_name": names.get(int(row.product_id or 0), ""),
                "campaign_key": row.campaign_key,
                "type": row.attribution_type,
                "confidence": float(row.confidence or 0),
                "order_amount": float(row.order_amount or 0),
                "reason": row.reason,
                "attributed_at": row.attributed_at,
            }
            for row in attributions
        ],
        "marketplace_mutations_performed": 0,
        "threads_mutations_performed": 0,
    }


def save_social_rule(
    *,
    keyword: str,
    reply_template: str,
    priority: int = 100,
    enabled: bool = True,
) -> dict[str, Any]:
    keyword = str(keyword or "").strip()
    reply_template = str(reply_template or "").strip()
    if not keyword:
        raise ValueError("감지 키워드가 필요합니다.")
    if not reply_template:
        raise ValueError("답글 템플릿이 필요합니다.")
    with get_db() as db:
        row = db.scalar(select(ThreadsAutomationRule).where(ThreadsAutomationRule.keyword == keyword))
        if row is None:
            row = ThreadsAutomationRule(keyword=keyword)
            db.add(row)
        row.reply_template = reply_template
        row.priority = max(0, min(int(priority), 9999))
        row.enabled = bool(enabled)
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "id": row.id,
            "keyword": row.keyword,
            "priority": row.priority,
            "enabled": row.enabled,
        }
