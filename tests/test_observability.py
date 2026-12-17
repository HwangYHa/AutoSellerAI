from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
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
                "receiver_name": "홍길동",
                "receiver_phone": "010-1234-5678",
                "shipping_address": "부산광역시 테스트로 1",
                "tracking_number": "1234567890",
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
    assert request["data"]["receiver_name"] == "[Filtered]"
    assert request["data"]["receiver_phone"] == "[Filtered]"
    assert request["data"]["shipping_address"] == "[Filtered]"
    assert request["data"]["tracking_number"] == "[Filtered]"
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


def test_observability_initialization_failure_never_blocks_api_startup(monkeypatch):
    import app.observability as observability

    service = "pytest-fail-open"
    observability._INITIALIZED_SERVICES.discard(service)
    observability._SERVICE_STATE.pop(service, None)

    monkeypatch.setattr(
        observability,
        "get_settings",
        lambda: SimpleNamespace(
            otel_service_name=service,
            otel_exporter_otlp_endpoint="http://invalid-otel",
            sentry_dsn="https://invalid-sentry",
            sentry_traces_sample_rate=0.1,
            otel_enabled=True,
        ),
    )
    monkeypatch.setattr(
        observability,
        "_configure_sentry",
        lambda _name: (_ for _ in ()).throw(RuntimeError("bad sentry config")),
    )
    monkeypatch.setattr(
        observability,
        "_configure_otel",
        lambda _app, _name: (_ for _ in ()).throw(RuntimeError("bad otel config")),
    )

    app = FastAPI()
    state = observability.install_fastapi_observability(app, service_name=service)

    assert state.sentry_enabled is False
    assert state.otel_enabled is False
    assert service in observability._INITIALIZED_SERVICES

    status = observability.observability_status(service)
    assert status["sentry_enabled"] is False
    assert status["sentry_requested"] is True
    assert status["otel_enabled"] is False
    assert status["otel_requested"] is True


def test_sentry_sdk_v3_configuration_avoids_removed_options(monkeypatch):
    import app.observability as observability
    import sentry_sdk

    captured = {}

    monkeypatch.setattr(
        observability,
        "get_settings",
        lambda: SimpleNamespace(
            sentry_dsn="https://public@example.invalid/1",
            env="production",
            sentry_traces_sample_rate=0.2,
            sentry_profiles_sample_rate=0.0,
        ),
    )
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))
    monkeypatch.setattr(sentry_sdk, "set_tag", lambda *args, **kwargs: None)

    assert observability._configure_sentry("pytest-sentry-v3") is True
    assert "send_default_pii" not in captured
    assert "profiles_sample_rate" not in captured
    assert captured["data_collection"]["user_info"] is False
    assert captured["data_collection"]["http_bodies"] == []
    assert captured["data_collection"]["gen_ai"] == {"inputs": False, "outputs": False}
    assert captured["data_collection"]["stack_frame_variables"]["mode"] == "denylist"


def test_background_capture_uses_sentry_v3_scope_api():
    source = __import__("pathlib").Path("app/observability.py").read_text(encoding="utf-8")
    assert "sentry_sdk.push_scope()" not in source
    assert "sentry_sdk.new_scope()" in source
