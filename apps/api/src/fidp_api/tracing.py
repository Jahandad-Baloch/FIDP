# apps/api/src/fidp_api/tracing.py
"""Distributed tracing context and OpenTelemetry telemetry initialization."""

from __future__ import annotations

import logging
import os
import re
import uuid
from collections.abc import Generator
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any

from .settings import get_settings

logger = logging.getLogger("fidp_tracing")

_TRACE_ID_CTX: ContextVar[str] = ContextVar("fidp_trace_id", default="")
_SPAN_ID_CTX: ContextVar[str] = ContextVar("fidp_span_id", default="")

W3C_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}$")


def new_trace_id() -> str:
    """Generate a valid 128-bit W3C trace ID as a 32-character hex string."""
    return uuid.uuid4().hex


def new_span_id() -> str:
    """Generate a valid 64-bit W3C span ID as a 16-character hex string."""
    return uuid.uuid4().hex[:16]


def set_trace_context(trace_id: str, span_id: str | None = None) -> tuple[Any, Any]:
    t_token = _TRACE_ID_CTX.set(trace_id)
    s_token = _SPAN_ID_CTX.set(span_id or new_span_id())
    return t_token, s_token


def reset_trace_context(tokens: tuple[Any, Any]) -> None:
    t_token, s_token = tokens
    _TRACE_ID_CTX.reset(t_token)
    _SPAN_ID_CTX.reset(s_token)


def get_current_trace_id() -> str:
    tid = _TRACE_ID_CTX.get()
    if not tid:
        tid = new_trace_id()
        _TRACE_ID_CTX.set(tid)
    return tid


def get_current_span_id() -> str:
    sid = _SPAN_ID_CTX.get()
    if not sid:
        sid = new_span_id()
        _SPAN_ID_CTX.set(sid)
    return sid


def parse_traceparent(header_value: str | None) -> tuple[str, str | None]:
    """Parses W3C traceparent header: 00-{trace_id}-{parent_id}-{flags}."""
    if not header_value:
        return new_trace_id(), None
    match = W3C_TRACEPARENT_RE.match(header_value.strip())
    if match:
        return match.group(1), match.group(2)
    return new_trace_id(), None


def init_opentelemetry(app: Any) -> None:
    """Optionally initializes OpenTelemetry instrumentation if configured with a real endpoint."""
    configure_langsmith_guard()
    settings = get_settings()

    endpoint = (settings.otel_endpoint or "").strip()

    # Ignore unconfigured or placeholder endpoints
    if not settings.is_otel_enabled or endpoint in ("", "TODO"):
        logger.info("OpenTelemetry exporter disabled. Using native W3C trace context propagation.")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": settings.otel_service_name})
        provider = TracerProvider(resource=resource)
        processor = BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
        provider.add_span_processor(processor)
        trace.set_tracer_provider(provider)

        FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)

        # Safely attempt SQLAlchemy instrumentation
        try:
            from .db.session import engine

            SQLAlchemyInstrumentor().instrument(engine=engine)
        except Exception as sqla_err:
            logger.debug(f"SQLAlchemy OTel instrumentation skipped: {sqla_err}")

        logger.info(f"OpenTelemetry initialized -> {endpoint}")
    except ImportError:
        logger.warning(
            "opentelemetry-sdk or exporter not installed. Trace IDs will propagate in-band."
        )


def configure_langsmith_guard() -> None:
    """Keep LangSmith strictly disabled unless explicitly opted in for local debugging."""
    settings = get_settings()
    if not settings.enable_langsmith:
        os.environ.pop("LANGCHAIN_TRACING_V2", None)
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
        return
    if settings.auth_mode == "token":
        logger.warning(
            "FIDP_ENABLE_LANGSMITH=true while FIDP_AUTH_MODE=token. "
            "Disable LangSmith in production/air-gapped deployments."
        )


def init_worker_opentelemetry(service_name: str = "fidp-worker") -> None:
    """Initialize OpenTelemetry TracerProvider and SQLAlchemy instrumentation for the worker."""
    configure_langsmith_guard()
    settings = get_settings()
    endpoint = (settings.otel_endpoint or "").strip()
    if not settings.is_otel_enabled or endpoint in ("", "TODO"):
        logger.info("Worker OpenTelemetry disabled. Using in-DB ledger & W3C trace context.")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)

        try:
            from .db.session import engine

            SQLAlchemyInstrumentor().instrument(engine=engine)
        except Exception as sqla_err:
            logger.debug(f"Worker SQLAlchemy OTel instrumentation skipped: {sqla_err}")

        logger.info(f"Worker OpenTelemetry initialized -> {endpoint}")
    except ImportError:
        logger.warning("opentelemetry-sdk not installed; worker tracing uses W3C context only.")


@contextmanager
def start_span(name: str, attributes: dict[str, Any] | None = None) -> Generator[Any]:
    """Create an OTel span if OTel is enabled & installed; otherwise zero-overhead no-op."""
    settings = get_settings()
    endpoint = (settings.otel_endpoint or "").strip()
    if not settings.is_otel_enabled or endpoint in ("", "TODO"):
        with nullcontext():
            yield None
        return

    try:
        from fidp_contracts.llm import TRACING_ATTR_TRACE_ID
        from opentelemetry import trace

        tracer = trace.get_tracer("fidp")
        with tracer.start_as_current_span(name) as span:
            span.set_attribute(TRACING_ATTR_TRACE_ID, get_current_trace_id())
            if attributes:
                for k, v in attributes.items():
                    if v is not None:
                        span.set_attribute(k, v)
            yield span
    except ImportError:
        yield None
