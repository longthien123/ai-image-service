"""Content-free GenAI telemetry (ported from techx_ai_common.observability).

Spans and metrics never contain prompts, answers or raw user ids. User and
session ids are pseudonymised with HMAC only when AI_TELEMETRY_HMAC_SECRET is set.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Callable, Iterator, TypeVar

from opentelemetry import metrics, trace
from opentelemetry.trace import SpanKind, Status, StatusCode

T = TypeVar("T")
logger = logging.getLogger("chatbot_core.observability")

_TRACER = trace.get_tracer("chatbot-core")
_METER = metrics.get_meter("chatbot-core")
_TOKENS = _METER.create_counter("app_ai_model_tokens", unit="tokens")
_COST = _METER.create_counter("app_ai_model_cost", unit="currency")
_REQUESTS = _METER.create_counter("app_ai_requests", unit="requests")
_LATENCY = _METER.create_histogram("app_ai_request_duration", unit="ms")
_GUARDRAIL = _METER.create_counter("app_ai_guardrail_events", unit="events")
_CACHE = _METER.create_counter("app_ai_cache_events", unit="events")


@dataclass(frozen=True)
class TelemetryContext:
    surface: str = "chatbot"
    user_id: str | None = None
    session_id: str | None = None


@dataclass
class UsageTotals:
    """Mutable per-request token totals, filled in by `call_model`."""

    input_tokens: int = 0
    output_tokens: int = 0


_USAGE: ContextVar[UsageTotals | None] = ContextVar("ai_usage_totals", default=None)
_CONTEXT: ContextVar[TelemetryContext] = ContextVar("ai_telemetry_context", default=TelemetryContext())


@dataclass(frozen=True)
class Pricing:
    input_per_million: Decimal
    output_per_million: Decimal
    currency: str = "USD"
    version: str = "config"


_PRICING: dict[str, Pricing] = {}


def configure_pricing(table: dict[str, dict[str, Any]]) -> None:
    """{"model-name": {"input_per_million": 0.3, "output_per_million": 2.5, "currency": "VND"}}"""
    _PRICING.clear()
    for model, cfg in (table or {}).items():
        _PRICING[model] = Pricing(
            Decimal(str(cfg["input_per_million"])),
            Decimal(str(cfg["output_per_million"])),
            str(cfg.get("currency", "USD")),
            str(cfg.get("version", "config")),
        )


def pseudonymize(raw_id: str | None, namespace: str) -> str | None:
    secret = os.environ.get("AI_TELEMETRY_HMAC_SECRET")
    if not secret or not raw_id:
        return None
    return hmac.new(secret.encode(), f"{namespace}:{raw_id}".encode(), hashlib.sha256).hexdigest()


@contextmanager
def telemetry_context(*, surface: str = "chatbot", user_id: str | None = None, session_id: str | None = None) -> Iterator[None]:
    token = _CONTEXT.set(TelemetryContext(surface, user_id, session_id))
    try:
        yield
    finally:
        _CONTEXT.reset(token)


@contextmanager
def collect_usage() -> Iterator[UsageTotals]:
    """Sum the tokens of every `call_model` made inside the block."""
    totals = UsageTotals()
    token = _USAGE.set(totals)
    try:
        yield totals
    finally:
        _USAGE.reset(token)


def estimated_cost(model: str, input_tokens: int | None, output_tokens: int | None) -> tuple[Decimal, Pricing] | None:
    pricing = _PRICING.get(model)
    if pricing is None or input_tokens is None or output_tokens is None:
        return None
    cost = (Decimal(input_tokens) * pricing.input_per_million + Decimal(output_tokens) * pricing.output_per_million) / Decimal(1_000_000)
    return cost, pricing


def call_model(
    invoke: Callable[[], T],
    *,
    model: str,
    provider: str,
    workflow_step: str,
    usage: Callable[[T], tuple[int | None, int | None]] = lambda r: (getattr(r, "input_tokens", None), getattr(r, "output_tokens", None)),
) -> T:
    """Invoke one provider call and emit one content-free GenAI span + token/cost metrics."""
    ctx = _CONTEXT.get()
    attributes: dict[str, Any] = {
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": provider,
        "gen_ai.request.model": model or "unknown",
        "app.ai.surface": ctx.surface,
        "app.ai.workflow_step": workflow_step,
        "app.ai.outcome": "ok",
    }
    for raw, ns, key in ((ctx.user_id, "user", "app.ai.user_pseudonym"), (ctx.session_id, "session", "app.ai.session_pseudonym")):
        pseudo = pseudonymize(raw, ns)
        if pseudo:
            attributes[key] = pseudo
    metric_attrs = {"surface": ctx.surface, "provider": provider, "model": model or "unknown", "step": workflow_step}
    with _TRACER.start_as_current_span(
        f"chat {model or 'unknown'}", kind=SpanKind.CLIENT, attributes=attributes,
        record_exception=False, set_status_on_exception=False,
    ) as span:
        try:
            result = invoke()
        except Exception as exc:
            span.set_attribute("app.ai.outcome", "error")
            span.set_attribute("error.type", type(exc).__name__)
            span.set_status(Status(StatusCode.ERROR))
            raise
        input_tokens, output_tokens = usage(result)
        totals = _USAGE.get()
        if totals is not None:
            totals.input_tokens += input_tokens or 0
            totals.output_tokens += output_tokens or 0
        if input_tokens is not None:
            span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
            _TOKENS.add(input_tokens, {**metric_attrs, "token_type": "input"})
        if output_tokens is not None:
            span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
            _TOKENS.add(output_tokens, {**metric_attrs, "token_type": "output"})
        cost = estimated_cost(model, input_tokens, output_tokens)
        if cost:
            amount, pricing = cost
            span.set_attribute("app.ai.estimated_cost", float(amount))
            span.set_attribute("app.ai.cost_currency", pricing.currency)
            _COST.add(float(amount), {**metric_attrs, "currency": pricing.currency, "pricing_version": pricing.version})
        return result


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    with _TRACER.start_as_current_span(name, attributes=attributes) as s:
        yield s


def record_request(route: str | None, status: str, latency_ms: int) -> None:
    attrs = {"route": route or "none", "status": status}
    _REQUESTS.add(1, attrs)
    _LATENCY.record(latency_ms, attrs)


def record_guardrail(stage: str, action: str, detectors: list[str]) -> None:
    for detector in detectors or ["none"]:
        _GUARDRAIL.add(1, {"stage": stage, "action": action, "detector": detector.split(":")[0]})


def record_cache(event: str) -> None:
    _CACHE.add(1, {"event": event})


def record_fallback(reason_class: str) -> None:
    trace.get_current_span().set_attribute("app.ai.outcome", "fallback")
    trace.get_current_span().set_attribute("app.ai.fallback.reason_class", reason_class or "UnknownError")


def setup_otel(service_name: str) -> bool:
    """Install the OTLP/HTTP SDK exporters when OTEL_EXPORTER_OTLP_ENDPOINT is set."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.warning("OTEL endpoint set but opentelemetry-sdk is not installed (pip install chatbot-core[telemetry])")
        return False
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())]))
    return True
