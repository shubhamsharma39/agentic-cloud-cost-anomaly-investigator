"""Prometheus metrics and OpenTelemetry tracing."""

import logging

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

from backend.config import Settings
from backend.domain import RecoveryAction

logger = logging.getLogger(__name__)
tracer = trace.get_tracer("agentic-cloud-cost-anomaly-investigator")

HTTP_REQUESTS = Counter("payment_ops_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("payment_ops_http_request_seconds", "Time to first response byte", ["method", "route"])
EVENTS_INGESTED = Counter("payment_ops_events_ingested_total", "New events stored", ["source"])
EVENTS_REJECTED = Counter("payment_ops_events_rejected_total", "Stream messages that failed validation")
CASES = Gauge("payment_ops_cases", "Payments by status", ["status"])
OPEN_INCIDENTS = Gauge("payment_ops_open_incidents", "Incidents with no recovery event")
INVESTIGATIONS = Counter("payment_ops_investigations_total", "Completed investigations", ["root_cause"])
RECOMMENDATIONS = Counter("payment_ops_recommendations_total", "Recommended actions", ["action"])
SAFETY_OVERRIDES = Counter("payment_ops_safety_overrides_total", "Proposals the safety engine replaced")
LLM_CALLS = Counter("payment_ops_llm_calls_total", "LLM calls", ["agent", "result"])
LLM_TOKENS = Counter("payment_ops_llm_tokens_total", "LLM tokens", ["kind"])
TOOL_CALLS = Counter("payment_ops_tool_calls_total", "Read-only lookups by agents", ["tool", "requested_by"])
AGENT_LATENCY = Histogram(
    "payment_ops_agent_seconds",
    "Time spent in each agent",
    ["agent"],
    buckets=(0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1, 2.5, 5, 10, 20),
)

# Start every series at zero, so Prometheus also sees the first increase.
for _action in RecoveryAction:
    RECOMMENDATIONS.labels(_action)


def configure_tracing(settings: Settings) -> TracerProvider | None:
    """Export spans when an OTLP endpoint is configured. Otherwise spans are no-ops."""
    if not settings.otel_exporter_otlp_endpoint:
        return None
    provider = TracerProvider(resource=Resource.create({"service.name": "agentic-cloud-cost-anomaly-investigator"}))
    endpoint = settings.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces"
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    logger.info("Exporting traces to %s", endpoint)
    return provider
