"""Export staging metrics, structured logs and per-request traces."""

from datetime import datetime
from time import time_ns


class Telemetry:
    def __init__(self, endpoint):
        from opentelemetry._logs import SeverityNumber
        from opentelemetry.context import get_current
        from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk._logs import LoggerProvider
        from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.trace import SpanKind, StatusCode
        from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Histogram, generate_latest

        resource = Resource.create({"service.name": "pervaya-liniya", "deployment.environment.name": "staging"})
        endpoint = endpoint.rstrip("/")
        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(BatchSpanProcessor(
            OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces", timeout=3),
            schedule_delay_millis=1000,
        ))
        logger_provider = LoggerProvider(resource=resource)
        logger_provider.add_log_record_processor(BatchLogRecordProcessor(
            OTLPLogExporter(endpoint=f"{endpoint}/v1/logs", timeout=3),
            schedule_delay_millis=1000,
        ))
        self.tracer = tracer_provider.get_tracer(__name__)
        self.logger = logger_provider.get_logger(__name__)
        self.span_kind = SpanKind
        self.status_code = StatusCode
        self.severity = SeverityNumber
        self.current_context = get_current

        self.registry = CollectorRegistry()
        self.content_type = CONTENT_TYPE_LATEST
        self.render_metrics = generate_latest
        self.requests = Counter(
            "triage_http_requests_total", "Handled API requests.", ("method", "route", "status"),
            registry=self.registry,
        )
        self.request_duration = Histogram(
            "triage_http_request_duration_seconds", "API request duration.", ("method", "route"),
            buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 4, 6, 8, 10, 12, 15, 20, 30),
            registry=self.registry,
        )
        self.model_attempts = Counter(
            "triage_llm_attempts_total", "Model attempts by outcome.", ("status",), registry=self.registry,
        )
        self.model_tokens = Counter(
            "triage_llm_tokens_total", "Tokens reported by the model.", ("direction",), registry=self.registry,
        )
        self.limit_rejections = Counter(
            "triage_limit_rejections_total", "Analyses rejected by limit.", ("kind",), registry=self.registry,
        )
        self.knowledge_lookups = Counter(
            "triage_knowledge_lookups_total", "Approved fragment lookups.", ("status",), registry=self.registry,
        )
        for status in ("ok", "not_found", "timeout"):
            self.knowledge_lookups.labels(status)
        for kind in ("request_rate_limited", "token_budget_exhausted"):
            self.limit_rejections.labels(kind)
        for direction in ("input", "output"):
            self.model_tokens.labels(direction)

    def start_request(self, method, route):
        return self.tracer.start_as_current_span(
            f"{method} {route}",
            kind=self.span_kind.SERVER,
            attributes={"http.request.method": method, "http.route": route},
        )

    def record_request(self, span, method, route, status, duration, analysis_id):
        status = int(status)
        self.requests.labels(method, route, str(status)).inc()
        self.request_duration.labels(method, route).observe(duration)
        attributes = {"http.request.method": method, "http.route": route, "http.response.status_code": status}
        if analysis_id:
            attributes["analysis_id"] = analysis_id
        span.set_attributes(attributes)
        if status >= 500:
            span.set_status(self.status_code.ERROR)
        self.emit(f"HTTP {method} {route} {status}", attributes, failed=status >= 500)

    def record_knowledge_lookup(self, source_id, status, started):
        ended = time_ns()
        self.knowledge_lookups.labels(status).inc()
        attributes = {"knowledge.lookup.status": status, "knowledge.lookup.duration_ms": (ended - started) / 1e6}
        if source_id is not None:
            attributes["source_id"] = source_id
        with self.tracer.start_as_current_span(
            "Approved knowledge lookup", attributes=attributes, start_time=started, end_on_exit=False,
        ) as span:
            if status == "timeout":
                span.set_status(self.status_code.ERROR, status)
            self.emit(f"Approved knowledge lookup {status}", attributes, failed=status == "timeout")
            span.end(end_time=ended)

    def record_model_attempt(self, event):
        status = event["status"]
        self.model_attempts.labels(status).inc()
        attributes = {
            "analysis_id": event["analysis_id"],
            "source_id": event["source_id"],
            "gen_ai.request.model": event["model"],
            "gen_ai.attempt": event["attempt"],
            "gen_ai.attempt.status": status,
            "gen_ai.attempt.duration_ms": event["latency_ms"],
        }
        for direction in ("input", "output"):
            tokens = event[f"{direction}_tokens"]
            if type(tokens) is int and tokens >= 0:
                self.model_tokens.labels(direction).inc(tokens)
                attributes[f"gen_ai.usage.{direction}_tokens"] = tokens
        if event["http_status"] is not None:
            attributes["http.response.status_code"] = event["http_status"]
        started = int(datetime.fromisoformat(event["started_at"]).timestamp() * 1_000_000_000)
        ended = min(started + event["latency_ms"] * 1_000_000, time_ns())
        with self.tracer.start_as_current_span(
            "Qwen draft", kind=self.span_kind.CLIENT, attributes=attributes, start_time=started, end_on_exit=False,
        ) as span:
            if status != "ok":
                span.set_status(self.status_code.ERROR, status)
            self.emit(f"Qwen draft {status}", attributes, failed=status != "ok")
            span.end(end_time=ended)

    def emit(self, body, attributes, *, failed=False):
        self.logger.emit(
            timestamp=time_ns(),
            context=self.current_context(),
            body=body,
            attributes=attributes,
            severity_number=self.severity.ERROR if failed else self.severity.INFO,
            severity_text="ERROR" if failed else "INFO",
        )

    def metrics_page(self):
        return self.content_type, self.render_metrics(self.registry).decode("utf-8")
