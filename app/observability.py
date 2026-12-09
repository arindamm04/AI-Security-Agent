"""
Phase 7: observability.

Metrics (Prometheus): numbers over time - request rate, latency, job outcomes, cache hits, blocks, tokens.
  API exposes them at GET /metrics; the worker serves its own on port 9100.
Traces (OpenTelemetry): the path of one request through FastAPI and its outgoing HTTP calls.
  Enabled only when OTEL_EXPORTER_OTLP_ENDPOINT is set (docker-compose sends them to Jaeger).
"""
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HTTP_REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("http_request_seconds", "HTTP request latency", ["method", "route"])
JOBS = Counter("research_jobs_total", "Finished research jobs", ["outcome"])  # done|blocked|error|cancelled|timeout
JOB_SECONDS = Histogram("research_job_seconds", "Research job duration",
                        buckets=(1, 5, 15, 30, 60, 120, 300, 600))
CACHE = Counter("research_cache_total", "Cache lookups", ["result"])  # hit|miss
SECURITY_BLOCKS = Counter("security_blocks_total", "Blocked requests", ["kind"])
LLM_TOKENS = Counter("llm_tokens_total", "LLM tokens used", ["function", "direction"])


def instrument_app(app: FastAPI) -> None:
    @app.middleware("http")
    async def _metrics(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        # Use the route TEMPLATE (/reports/{report_id}), not the raw path, or every id becomes a new series
        route = getattr(request.scope.get("route"), "path", "unmatched")
        HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        HTTP_LATENCY.labels(request.method, route).observe(time.perf_counter() - start)
        return response

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    setup_tracing(app)


def setup_tracing(app: FastAPI | None = None, service: str = "research-api") -> None:
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")))
    trace.set_tracer_provider(provider)
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
