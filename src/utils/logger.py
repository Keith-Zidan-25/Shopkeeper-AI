"""
utils/logger.py — OpenTelemetry tracing + structured console logging.

Supports two exporters selected via .env:
  OTEL_EXPORTER=console   → pretty-prints spans to stdout (default / local dev)
  OTEL_EXPORTER=gcp       → ships traces to Google Cloud Trace
"""
from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from typing import Generator

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.sdk.resources import Resource
from rich.console import Console
from rich.logging import RichHandler
from rich.theme import Theme

# ── Rich console ──────────────────────────────────────────────────────────────
_theme = Theme({
    "info":    "bold cyan",
    "warning": "bold yellow",
    "error":   "bold red",
    "success": "bold green",
    "agent":   "bold magenta",
})
console = Console(theme=_theme)

# ── Standard library logger ──────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[RichHandler(console=console, rich_tracebacks=True, show_time=True)],
)
log = logging.getLogger("shopkeep")


# ── OpenTelemetry setup ───────────────────────────────────────────────────────
def _build_tracer_provider() -> TracerProvider:
    resource = Resource.create({
        "service.name": os.getenv("OTEL_SERVICE_NAME", "shopkeep-ai"),
        "service.version": "0.1.0",
    })
    provider = TracerProvider(resource=resource)

    exporter_type = os.getenv("OTEL_EXPORTER", "console").lower()

    if exporter_type == "gcp":
        try:
            from opentelemetry.exporter.gcp.trace import CloudTraceSpanExporter  # type: ignore
            
            exporter = CloudTraceSpanExporter(
                project_id=os.getenv("GOOGLE_CLOUD_PROJECT")
            )
            provider.add_span_processor(BatchSpanProcessor(exporter))
            log.info("OTel exporter: Google Cloud Trace")
    
        except ImportError:
            log.warning("opentelemetry-exporter-gcp-trace not installed; falling back to console")
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    
    else:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        log.info("OTel exporter: console")

    return provider


_provider = _build_tracer_provider()
trace.set_tracer_provider(_provider)
tracer = trace.get_tracer("shopkeep.agents")


# ── Convenience helpers ───────────────────────────────────────────────────────
@contextmanager
def span(name: str, **attrs) -> Generator[trace.Span, None, None]:
    """Context manager that wraps a block in an OTel span."""
    
    with tracer.start_as_current_span(name) as s:
        for k, v in attrs.items():
            s.set_attribute(k, str(v))
        t0 = time.perf_counter()
        
        try:
            yield s
        finally:
            elapsed = (time.perf_counter() - t0) * 1000
            s.set_attribute("duration_ms", f"{elapsed:.1f}")
            log.debug(f"[span] {name} completed in {elapsed:.1f}ms")


def agent_log(agent_name: str, message: str, level: str = "info") -> None:
    """Logs a message with the agent name prefixed, using Rich styling."""
    
    prefix = f"[agent][{agent_name}][/agent]"
    getattr(log, level)(f"{prefix} {message}")