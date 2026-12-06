"""OpenTelemetry distributed tracing linking agent turns, tools, and memory tasks."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from voyage_concierge.config.settings import Settings, get_settings

_TRACING_INITIALIZED = False
_IN_MEMORY_EXPORTER: InMemorySpanExporter | None = None


def configure_tracing(settings: Settings | None = None) -> trace.Tracer:
    """Initialize OpenTelemetry TracerProvider with Cloud Trace or in-memory exporter."""
    global _TRACING_INITIALIZED, _IN_MEMORY_EXPORTER
    cfg = settings or get_settings()

    if not _TRACING_INITIALIZED:
        resource = Resource.create(
            {
                "service.name": "voyage-concierge-agent",
                "service.version": "1.0.0",
                "cloud.provider": "gcp",
            }
        )
        provider = TracerProvider(resource=resource)

        if cfg.enable_cloud_trace:
            try:
                from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

                provider.add_span_processor(
                    BatchSpanProcessor(
                        CloudTraceSpanExporter(project_id=cfg.google_cloud_project)
                    )
                )
            except Exception:
                _IN_MEMORY_EXPORTER = InMemorySpanExporter()
                provider.add_span_processor(SimpleSpanProcessor(_IN_MEMORY_EXPORTER))
        else:
            _IN_MEMORY_EXPORTER = InMemorySpanExporter()
            provider.add_span_processor(SimpleSpanProcessor(_IN_MEMORY_EXPORTER))

        trace.set_tracer_provider(provider)
        _TRACING_INITIALIZED = True

    return trace.get_tracer("voyage_concierge")


def get_in_memory_spans() -> list[Any]:
    """Return captured OpenTelemetry spans when running in local/test mode."""
    if _IN_MEMORY_EXPORTER is None:
        return []
    return list(_IN_MEMORY_EXPORTER.get_finished_spans())


def clear_in_memory_spans() -> None:
    """Clear captured spans between test runs."""
    if _IN_MEMORY_EXPORTER is not None:
        _IN_MEMORY_EXPORTER.clear()


def current_trace_ids() -> tuple[str | None, str | None]:
    """Extract active W3C trace_id and span_id hex strings for log correlation."""
    span = trace.get_current_span()
    ctx = span.get_span_context()
    if not ctx or not ctx.is_valid:
        return None, None
    return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"


@contextmanager
def trace_span(
    name: str,
    attributes: dict[str, Any] | None = None,
) -> Iterator[trace.Span]:
    """Context manager creating a linked OpenTelemetry span with safe attributes."""
    tracer = configure_tracing()
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, value in attributes.items():
                if value is not None:
                    span.set_attribute(key, str(value))
        yield span
