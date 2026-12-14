from __future__ import annotations

from fastapi.testclient import TestClient

from app.observability import scrub_sentry_event
from app.os.api import app


client = TestClient(app)


def test_request_id_is_preserved_on_health_response():
    response = client.get("/health", headers={"X-Request-ID": "pytest-request-123"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "pytest-request-123"


def test_request_id_is_generated_when_missing():
    response = client.get("/health")
    assert response.status_code == 200
    request_id = response.headers.get("X-Request-ID", "")
    assert len(request_id) >= 16


def test_sentry_scrubber_filters_credentials_and_user_pii():
    event = {
        "request": {
            "headers": {
                "Authorization": "Bearer secret",
                "Cookie": "session=secret",
                "X-AutoSeller-Session": "very-secret",
                "User-Agent": "pytest",
            },
            "cookies": {"session": "secret"},
            "data": {
                "email": "operator@example.com",
                "password": "plain-password",
                "nested": {
                    "access_token": "token-value",
                    "safe": "ok",
                },
            },
        },
        "user": {
            "email": "operator@example.com",
            "ip_address": "127.0.0.1",
        },
    }

    cleaned = scrub_sentry_event(event)
    assert cleaned is not None
    request = cleaned["request"]
    assert request["headers"]["Authorization"] == "[Filtered]"
    assert request["headers"]["Cookie"] == "[Filtered]"
    assert request["headers"]["X-AutoSeller-Session"] == "[Filtered]"
    assert request["headers"]["User-Agent"] == "pytest"
    assert request["cookies"] == "[Filtered]"
    assert request["data"]["password"] == "[Filtered]"
    assert request["data"]["nested"]["access_token"] == "[Filtered]"
    assert request["data"]["nested"]["safe"] == "ok"
    assert "user" not in cleaned


def test_v4_observability_status_is_privacy_safe():
    response = client.get("/api/v4/operations/observability")
    assert response.status_code == 200
    body = response.json()
    assert body["request_id_enabled"] is True
    assert body["send_default_pii"] is False
    assert "sentry_enabled" in body
    assert "otel_enabled" in body
    assert "otel_endpoint_configured" in body
