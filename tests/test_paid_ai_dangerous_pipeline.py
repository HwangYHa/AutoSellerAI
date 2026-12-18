from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.media import ai_detail_page, thumbnail
from app.os.approval_execution import _ACTION_EVENT
from app.os.commands import COMMAND_ROUTES, command_route
from app.os.dangerous_guardrails import DANGEROUS_ACTIONS
from app.os.tasks import DANGEROUS_TASK_TYPES, queue_for_task


def _settings():
    return SimpleNamespace(
        image_ai_enabled=True,
        image_ai_provider="openai",
        openai_api_key="test-key",
        image_ai_model="gpt-image-2",
        image_ai_size="1024x1024",
        image_ai_quality="medium",
        image_ai_detail_count=1,
        image_thumbnail_size="1024x1024",
        image_thumbnail_quality="medium",
        image_output_dir="data/generated",
    )


def test_paid_ai_image_is_dangerous_outbox_command():
    assert _ACTION_EVENT["ai.image.generate"] == "ai.image.generate"
    assert COMMAND_ROUTES["ai.image.generate"] == ("paid_ai_generation", "dangerous")
    assert command_route("ai.image.generate") == ("paid_ai_generation", "dangerous")
    assert "paid_ai_generation" in DANGEROUS_TASK_TYPES
    assert queue_for_task("paid_ai_generation", "image") == "dangerous"
    assert "ai.image.generate" in DANGEROUS_ACTIONS


def test_direct_paid_detail_image_call_is_blocked_before_http(monkeypatch):
    monkeypatch.setattr(ai_detail_page, "get_settings", _settings)
    monkeypatch.setattr(ai_detail_page, "_download_reference", lambda _url: None)

    def must_not_call(**_kwargs):
        raise AssertionError("direct paid AI path must not reach OpenAI")

    monkeypatch.setattr(ai_detail_page, "_request_image", must_not_call)

    with pytest.raises(PermissionError, match="Approval"):
        ai_detail_page.generate_detail_images(
            {"id": 1, "sku": "PAID-1", "name": "일반 상품"},
            count=1,
        )


def test_direct_generative_thumbnail_call_is_blocked_before_http(monkeypatch):
    monkeypatch.setattr(thumbnail, "get_settings", _settings)
    monkeypatch.setattr(thumbnail, "_download_reference", lambda _url: None)

    def must_not_call(**_kwargs):
        raise AssertionError("direct paid AI path must not reach OpenAI")

    monkeypatch.setattr(thumbnail, "_request_image", must_not_call)

    with pytest.raises(PermissionError, match="Approval"):
        thumbnail.generate_thumbnail(
            {"id": 1, "sku": "PAID-2", "name": "일반 상품", "category": "생활용품"},
        )
