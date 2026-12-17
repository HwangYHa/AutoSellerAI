"""Privacy-safe observability foundation for AutoSellerAI Commerce OS.

Local defaults send nothing externally. Sentry is enabled only when SENTRY_DSN is
configured. OpenTelemetry is enabled only when OTEL_ENABLED=true and an OTLP
endpoint is configured.
"""
from __future__ import annotations

import contextvars
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import FastAPI, Request
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings


logger = logging.getLogger(__name__)

_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "autoseller_request_id", default=""
)
_INITIALIZED_SERVICES: set[str] = set()
_OTEL_PROVIDERS: dict[str, Any] = {}
_SERVICE_STATE: dict[str, ObservabilityState] = {}


_SENSITIVE_HEADER_NAMES = {
    "authorization",
    "cookie",
    "set-cookie",
    "x-autoseller-session",
    "x-api-key",
    "api-key",
}
_SENSITIVE_BODY_KEYS = {
    "password",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "client_secret",
    "api_key",
    "authorization",
    "cookie",
    "buyer_name",
    "receiver_name",
    "receiver_phone",
    "phone",
    "shipping_address",
    "address",
    "shipping_message",
    "tracking_number",
}


@dataclass(frozen=True)
class ObservabilityState:
    service_name: str
    sentry_enabled: bool
    otel_enabled: bool
    otel_endpoint_configured: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "service_name": self.service_name,
            "sentry_enabled": self.sentry_enabled,
            "otel_enabled": self.otel_enabled,
            "otel_endpoint_configured": self.otel_endpoint_configured,
        }


def current_request_id() -> str:
    return _request_id_var.get("")


def _clamp_rate(value: float) -> float:
    try:
        return max(0.0, min(float(value), 1.0))
    except Exception:
        return 0.0


def _scrub_mapping(value: Any) -> Any:
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).strip().lower()
            if normalized in _SENSITIVE_BODY_KEYS or any(
                token in normalized
                for token in (
                    "password", "secret", "token", "authorization", "cookie",
                    "phone", "address", "tracking", "receiver", "buyer_name",
                    "shipping_message",
                )
            ):
                cleaned[str(key)] = "[Filtered]"
            else:
                cleaned[str(key)] = _scrub_mapping(item)
        return cleaned
    if isinstance(value, list):
        return [_scrub_mapping(item) for item in value]
    return value


def scrub_sentry_event(event: dict[str, Any], hint: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Remove credentials and user PII before an event leaves the process."""
    _ = hint
    request = event.get("request")
    if isinstance(request, dict):
        headers = request.get("headers")
        if isinstance(headers, dict):
            request["headers"] = {
                key: ("[Filtered]" if str(key).lower() in _SENSITIVE_HEADER_NAMES else value)
                for key, value in headers.items()
            }
        elif isinstance(headers, list):
            request["headers"] = [
                [key, "[Filtered]" if str(key).lower() in _SENSITIVE_HEADER_NAMES else value]
                for key, value in headers
            ]
        if "cookies" in request:
            request["cookies"] = "[Filtered]"
        if "data" in request:
            request["data"] = _scrub_mapping(request.get("data"))

    # Do not transmit Sentry's user object by default. Tenant/user correlation should
    # use non-PII ids/tags added explicitly by the application.
    event.pop("user", None)
    return event


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable):
        incoming = str(request.headers.get("x-request-id") or "").strip()
        request_id = incoming[:128] if incoming else uuid.uuid4().hex
        token = _request_id_var.set(request_id)

        try:
            try:
                import sentry_sdk

                sentry_sdk.set_tag("request_id", request_id)
            except Exception:
                pass

            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            _request_id_var.reset(token)


def _configure_sentry(service_name: str) -> bool:
    settings = get_settings()
    dsn = str(settings.sentry_dsn or "").strip()
    if not dsn:
        return False

    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration

    data_collection = {
        "user_info": False,
        "http_bodies": [],
        "graphql": {"document": False, "variables": False},
        "gen_ai": {"inputs": False, "outputs": False},
        "mcp": {"inputs": False, "outputs": False},
        "database_query_data": False,
        "queues": False,
        "stack_frame_variables": {
            "mode": "denylist",
            "terms": ["password", "secret", "token", "authorization", "cookie", "api_key"],
        },
        "http_headers": {
            "request": {
                "mode": "denylist",
                "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
            },
        },
        "cookies": {
            "mode": "denylist",
            "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
        },
        "url_query_params": {
            "mode": "denylist",
            "terms": ["forwarded", "-ip", "remote-", "via", "-user"],
        },
    }
    init_options: dict[str, Any] = {
        "dsn": dsn,
        "environment": str(settings.env or "local"),
        "release": str(os.getenv("APP_RELEASE", "") or "") or None,
        "integrations": [FastApiIntegration()],
        "data_collection": data_collection,
        "traces_sample_rate": _clamp_rate(settings.sentry_traces_sample_rate),
        "before_send": scrub_sentry_event,
        "server_name": service_name,
    }
    profile_rate = _clamp_rate(settings.sentry_profiles_sample_rate)
    if profile_rate > 0:
        init_options["profile_session_sample_rate"] = profile_rate
        init_options["profile_lifecycle"] = "trace"

    sentry_sdk.init(**init_options)
    sentry_sdk.set_tag("service", service_name)
    return True


def _configure_otel(app: FastAPI, service_name: str) -> bool:
    settings = get_settings()
    if not bool(settings.otel_enabled):
        return False

    endpoint = str(settings.otel_exporter_otlp_endpoint or "").strip()
    if not endpoint:
        return False

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": service_name,
                "deployment.environment": str(settings.env or "local"),
                "service.version": str(os.getenv("APP_RELEASE", "") or "dev"),
            }
        )
    )
    exporter = OTLPSpanExporter(endpoint=endpoint)
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls="/health",
    )
    _OTEL_PROVIDERS[service_name] = provider
    return True


def install_fastapi_observability(app: FastAPI, *, service_name: str | None = None) -> ObservabilityState:
    settings = get_settings()
    name = str(service_name or settings.otel_service_name or "autoseller-api").strip()

    app.add_middleware(RequestIdMiddleware)

    sentry_enabled = False
    otel_enabled = False
    if name not in _INITIALIZED_SERVICES:
        try:
            sentry_enabled = _configure_sentry(name)
        except Exception:
            logger.exception("Sentry initialization failed for service=%s; continuing without Sentry", name)
            sentry_enabled = False

        try:
            otel_enabled = _configure_otel(app, name)
        except Exception:
            logger.exception("OpenTelemetry initialization failed for service=%s; continuing without OTEL", name)
            otel_enabled = False

        _INITIALIZED_SERVICES.add(name)
    else:
        previous = _SERVICE_STATE.get(name)
        if previous is not None:
            sentry_enabled = previous.sentry_enabled
            otel_enabled = previous.otel_enabled
        else:
            state = observability_status(name)
            sentry_enabled = bool(state["sentry_enabled"])
            otel_enabled = bool(state["otel_enabled"])

    result = ObservabilityState(
        service_name=name,
        sentry_enabled=sentry_enabled,
        otel_enabled=otel_enabled,
        otel_endpoint_configured=bool(str(settings.otel_exporter_otlp_endpoint or "").strip()),
    )
    _SERVICE_STATE[name] = result
    return result


def observability_status(service_name: str | None = None) -> dict[str, Any]:
    settings = get_settings()
    name = str(service_name or settings.otel_service_name or "autoseller-api").strip()
    actual = _SERVICE_STATE.get(name)
    return {
        "service_name": name,
        "sentry_enabled": actual.sentry_enabled if actual is not None else False,
        "sentry_requested": bool(str(settings.sentry_dsn or "").strip()),
        "sentry_traces_sample_rate": _clamp_rate(settings.sentry_traces_sample_rate),
        "otel_enabled": actual.otel_enabled if actual is not None else False,
        "otel_requested": bool(settings.otel_enabled),
        "otel_endpoint_configured": bool(str(settings.otel_exporter_otlp_endpoint or "").strip()),
        "request_id_enabled": True,
        "send_default_pii": False,
    }


def capture_exception(
    exc: BaseException,
    *,
    tags: dict[str, Any] | None = None,
    service_name: str = "autoseller-worker",
) -> None:
    """Capture background-worker exceptions when Sentry is enabled."""
    settings = get_settings()
    if not str(settings.sentry_dsn or "").strip():
        return
    try:
        if service_name not in _INITIALIZED_SERVICES:
            _configure_sentry(service_name)
            _INITIALIZED_SERVICES.add(service_name)

        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag("request_id", current_request_id() or "background")
            scope.set_tag("service", service_name)
            safe_tags = _scrub_mapping(tags or {})
            for key, value in safe_tags.items():
                scope.set_tag(str(key), str(value))
            sentry_sdk.capture_exception(exc)
    except Exception:
        # Observability must never break commerce operations.
        return
