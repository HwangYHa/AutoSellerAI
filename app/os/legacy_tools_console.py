"""Specialized legacy tool read models for the Next.js Commerce Console.

This module centralizes legacy Threads/SEO/Image Studio data behind Commerce OS v4.
It intentionally keeps costly or externally mutating actions explicit and separate.
"""
from __future__ import annotations

import json
import os
from typing import Any

from sqlalchemy import desc, select

from app.db import get_db
from app.image_studio.body_profiles import BODY_PROFILE_META
from app.image_studio.sd_webui_client import StableDiffusionWebUIClient
from app.image_studio.service import (
    generation_to_dict,
    get_image_queue_status,
    list_generations,
)
from app.seo.market_models import MarketSeoAudit, ensure_market_seo_schema
from app.seo.market_optimizer import MarketSeoOptimizer
from app.social.threads.auth import credential_status
from app.social.threads.growth_models import ScheduledSocialPost, SocialContentDraft
from app.social.threads.migrations import ensure_threads_schema
from app.social.threads.models import ThreadsAutomationRule, ThreadsComment, ThreadsPost


def _iso(value: Any) -> str:
    return value.isoformat() if value is not None and hasattr(value, "isoformat") else ""


def threads_tools_board(limit: int = 100) -> dict[str, Any]:
    ensure_threads_schema()
    safe_limit = max(1, min(int(limit), 300))
    try:
        credentials = credential_status()
    except Exception as exc:
        credentials = {"configured": False, "error": str(exc)[:300]}

    with get_db() as db:
        posts = list(
            db.scalars(select(ThreadsPost).order_by(desc(ThreadsPost.published_at)).limit(safe_limit)).all()
        )
        comments = list(
            db.scalars(select(ThreadsComment).order_by(desc(ThreadsComment.received_at)).limit(safe_limit)).all()
        )
        rules = list(
            db.scalars(select(ThreadsAutomationRule).order_by(ThreadsAutomationRule.priority, ThreadsAutomationRule.id).limit(safe_limit)).all()
        )
        drafts = list(
            db.scalars(select(SocialContentDraft).order_by(desc(SocialContentDraft.created_at)).limit(safe_limit)).all()
        )
        schedules = list(
            db.scalars(select(ScheduledSocialPost).order_by(desc(ScheduledSocialPost.scheduled_at)).limit(safe_limit)).all()
        )

    leads = [row for row in comments if float(row.purchase_intent_score or 0) >= 0.70]
    human = [row for row in comments if bool(row.requires_human)]

    return {
        "credentials": credentials,
        "metrics": {
            "posts": len(posts),
            "comments": len(comments),
            "leads": len(leads),
            "human_required": len(human),
            "drafts": len(drafts),
            "scheduled": sum(1 for row in schedules if row.status in {"scheduled", "publishing"}),
            "rules": len(rules),
            "enabled_rules": sum(1 for row in rules if row.enabled),
        },
        "posts": [
            {
                "id": row.id,
                "threads_post_id": row.threads_post_id,
                "product_id": row.product_id,
                "campaign_key": row.campaign_key,
                "content": row.content,
                "status": row.status,
                "published_at": _iso(row.published_at),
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
                "requires_human": bool(row.requires_human),
                "processed": bool(row.processed),
                "received_at": _iso(row.received_at),
            }
            for row in comments
        ],
        "leads": [
            {
                "id": row.id,
                "username": row.author_username,
                "text": row.comment_text,
                "intent": row.intent,
                "purchase_intent": float(row.purchase_intent_score or 0),
                "requires_human": bool(row.requires_human),
            }
            for row in leads[:safe_limit]
        ],
        "rules": [
            {
                "id": row.id,
                "keyword": row.keyword,
                "reply_template": row.reply_template,
                "product_id": row.product_id,
                "enabled": bool(row.enabled),
                "priority": int(row.priority or 100),
            }
            for row in rules
        ],
        "drafts": [
            {
                "id": row.id,
                "product_id": row.product_id,
                "angle": row.angle,
                "body": row.body,
                "score": float(row.score or 0),
                "status": row.status,
                "target_platform": row.target_platform,
                "created_at": _iso(row.created_at),
            }
            for row in drafts
        ],
        "schedules": [
            {
                "id": row.id,
                "product_id": row.product_id,
                "campaign_key": row.campaign_key,
                "content": row.content,
                "scheduled_at": _iso(row.scheduled_at),
                "status": row.status,
                "media_type": row.media_type,
                "error": row.error,
            }
            for row in schedules
        ],
    }


def create_threads_rule(
    keyword: str,
    reply_template: str,
    *,
    product_id: int | None = None,
    priority: int = 100,
    enabled: bool = True,
) -> dict[str, Any]:
    ensure_threads_schema()
    clean_keyword = str(keyword or "").strip()
    clean_reply = str(reply_template or "").strip()
    if not clean_keyword or not clean_reply:
        raise ValueError("감지 키워드와 답글 내용이 필요합니다.")
    with get_db() as db:
        existing = db.scalar(select(ThreadsAutomationRule).where(ThreadsAutomationRule.keyword == clean_keyword))
        if existing:
            raise ValueError("이미 등록된 감지 키워드입니다.")
        row = ThreadsAutomationRule(
            keyword=clean_keyword[:100],
            reply_template=clean_reply[:450],
            product_id=product_id,
            priority=max(0, min(int(priority), 999)),
            enabled=bool(enabled),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "id": row.id,
            "keyword": row.keyword,
            "enabled": row.enabled,
            "priority": row.priority,
        }


def seo_tools_board(limit: int = 100) -> dict[str, Any]:
    ensure_market_seo_schema()
    safe_limit = max(1, min(int(limit), 300))
    with get_db() as db:
        rows = list(
            db.scalars(
                select(MarketSeoAudit)
                .order_by(desc(MarketSeoAudit.analyzed_at))
                .limit(safe_limit)
            ).all()
        )
    return {
        "capabilities": MarketSeoOptimizer.capabilities(),
        "metrics": {
            "audits": len(rows),
            "critical": sum(int(row.critical_count or 0) for row in rows),
            "warnings": sum(int(row.warning_count or 0) for row in rows),
            "approved": sum(1 for row in rows if row.status == "APPROVED"),
            "applied": sum(1 for row in rows if row.status == "APPLIED"),
        },
        "audits": [
            {
                "id": row.id,
                "product_id": row.product_id,
                "listing_id": row.listing_id,
                "platform": row.platform,
                "platform_product_id": row.platform_product_id,
                "product_name": row.product_name,
                "quality_score": float(row.quality_score or 0),
                "proposed_score": float(row.proposed_score or 0),
                "opportunity_score": float(row.opportunity_score or 0),
                "priority_grade": row.priority_grade,
                "classification": row.classification,
                "issue_count": int(row.issue_count or 0),
                "critical_count": int(row.critical_count or 0),
                "warning_count": int(row.warning_count or 0),
                "recent_orders": int(row.recent_orders or 0),
                "sales_protected": bool(row.sales_protected),
                "status": row.status,
                "error": row.error,
                "analyzed_at": _iso(row.analyzed_at),
            }
            for row in rows
        ],
    }


def sync_seo_catalog(platforms: list[str]) -> dict[str, Any]:
    allowed = [x for x in platforms if x in {"coupang", "smartstore"}]
    if not allowed:
        raise ValueError("동기화할 판매채널을 선택하세요.")
    return {
        "ok": True,
        "results": MarketSeoOptimizer.sync_catalog(allowed),
        "marketplace_mutations_performed": 0,
    }


def image_tools_board(limit: int = 50) -> dict[str, Any]:
    queue = get_image_queue_status()
    rows = list_generations(limit=max(1, min(int(limit), 100)))
    return {
        "queue": queue,
        "webui": {
            "base_url": os.getenv("SD_WEBUI_URL", "http://127.0.0.1:7860"),
            "docker_url": os.getenv("SD_WEBUI_DOCKER_URL", "http://host.docker.internal:7860"),
        },
        "profiles": [
            {"name": name, **dict(meta)}
            for name, meta in BODY_PROFILE_META.items()
        ],
        "generations": [generation_to_dict(row) for row in rows],
    }


def probe_image_webui() -> dict[str, Any]:
    caps = StableDiffusionWebUIClient(timeout_seconds=30).capabilities()
    return caps.model_dump()
