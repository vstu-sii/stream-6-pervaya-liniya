"""HTTP server for the support triage MVP."""

import argparse
import json
import os
import re
import sqlite3
from base64 import b64encode
from hmac import compare_digest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from app.limits import LimitExceeded, WindowBudget
from app.store import QUEUES, ROOT, Store
from app.telemetry import Telemetry
from ml.models.baseline import DEFAULT_URL, MODEL_ID, TOKEN_LIMIT, BaselineGenerator
from ml.prompts_v2.variants import VARIANTS
from ml.tracing.jsonl import TraceLog


STATIC = {
    "/": ("frontend/index.html", "text/html"),
    "/app.js": ("frontend/app.js", "text/javascript"),
    "/style.css": ("frontend/style.css", "text/css"),
}
ANALYSES_PATH = "/api/v1/analyses"
DECISIONS_PATH = "/api/v1/decisions"
DECISION_PATH = re.compile(r"/api/v1/analyses/([^/]+)/decision")
MAX_BODY_SIZE = 64 * 1024
MAX_TEXT_LENGTH = 4000
KNOWLEDGE_PATH = ROOT / "data/knowledge/lab5.jsonl"
LIMIT_MESSAGES = {
    "request_rate_limited": "Лимит разборов на минуту исчерпан. Повторите попытку позже.",
    "token_budget_exhausted": "Бюджет токенов модели на минуту исчерпан. Повторите попытку позже.",
}


def observe_request(handle):
    def observed(self):
        telemetry = getattr(self.server, "telemetry", None)
        if telemetry is None:
            return handle(self)
        path = urlsplit(self.path).path
        if path in STATIC or path in ("/health", "/metrics"):
            return handle(self)
        if path in (ANALYSES_PATH, DECISIONS_PATH):
            route = path
        elif DECISION_PATH.fullmatch(path):
            route = "/api/v1/analyses/{analysis_id}/decision"
        else:
            route = "unmatched"
        started = monotonic()
        with telemetry.start_request(self.command, route) as span:
            self.trace_id = f"{span.get_span_context().trace_id:032x}"
            self.response_status = HTTPStatus.INTERNAL_SERVER_ERROR
            self.analysis_id = None
            try:
                return handle(self)
            finally:
                self.trace_id = None
                telemetry.record_request(
                    span, self.command, route, self.response_status, monotonic() - started, self.analysis_id,
                )
    return observed


class Handler(BaseHTTPRequestHandler):
    @observe_request
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/health":
            self.respond(HTTPStatus.OK, "application/json", '{"status":"ok"}')
            return
        if url.path == "/metrics" and (telemetry := getattr(self.server, "telemetry", None)) is not None:
            content_type, payload = telemetry.metrics_page()
            self.respond(HTTPStatus.OK, content_type, payload)
            return
        if not self._require_operator():
            return
        if url.path in STATIC:
            file, content_type = STATIC[url.path]
            body = (ROOT / file).read_text(encoding="utf-8")
            self.respond(HTTPStatus.OK, f"{content_type}; charset=utf-8", body)
            return

        try:
            if url.path == DECISIONS_PATH:
                self._list_decisions(url.query)
            elif match := DECISION_PATH.fullmatch(url.path):
                decision = self.server.store.get_decision(match[1])
                if decision is None:
                    self._missing_decision()
                else:
                    self.analysis_id = decision["analysis_id"]
                    self._json(HTTPStatus.OK, decision)
            else:
                self._unknown_route()
        except sqlite3.Error:
            self._storage_error()

    @observe_request
    def do_POST(self):
        if not self._require_operator():
            return
        if urlsplit(self.path).path != ANALYSES_PATH:
            self._unknown_route()
            return
        try:
            if limit := self.server.request_limit:
                limit.reserve()
            text = self._read_text("ticket_text")
            if text is not None:
                analysis = self.server.store.add_analysis(text)
                self.analysis_id = analysis["id"]
                self._json(HTTPStatus.CREATED, analysis)
        except LimitExceeded as error:
            if self.server.telemetry is not None:
                self.server.telemetry.limit_rejections.labels(error.code).inc()
            self._error(HTTPStatus.TOO_MANY_REQUESTS, error.code, LIMIT_MESSAGES[error.code], retry_after=error.retry_after)
        except sqlite3.Error:
            self._storage_error()

    @observe_request
    def do_PUT(self):
        if not self._require_operator():
            return
        match = DECISION_PATH.fullmatch(urlsplit(self.path).path)
        if match is None:
            self._unknown_route()
            return
        note = self._read_text("note")
        if note is None:
            return
        try:
            decision, inserted = self.server.store.confirm(match[1], note)
        except sqlite3.Error:
            self._storage_error()
            return

        if decision is not None:
            self.analysis_id = decision["analysis_id"]
        if decision is None:
            self._missing_decision()
        elif decision["note"] != note:
            self._error(HTTPStatus.CONFLICT, "decision_conflict", "Решение уже подтверждено с другим текстом.")
        elif inserted:
            self._json(HTTPStatus.CREATED, decision, location=match[0])
        else:
            self._json(HTTPStatus.OK, decision)

    def _list_decisions(self, query):
        params = parse_qs(query, keep_blank_values=True)
        queues = params.get("queue", [None])
        limits = params.get("limit", ["50"])
        if len(queues) != 1 or len(limits) != 1:
            self._invalid_query()
            return
        queue = queues[0]
        try:
            limit = int(limits[0])
        except ValueError:
            self._invalid_query()
            return
        if (queue is not None and queue not in QUEUES) or not 1 <= limit <= 100:
            self._invalid_query()
            return
        self._json(HTTPStatus.OK, self.server.store.list_decisions(queue, limit))

    def _read_text(self, field):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if 0 < length <= MAX_BODY_SIZE and self.headers.get_content_type() == "application/json":
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                if isinstance(data, dict) and data.keys() == {field}:
                    value = data[field]
                    if isinstance(value, str) and len(value) <= MAX_TEXT_LENGTH and value.strip():
                        value.encode("utf-8")
                        return value.strip()
        except ValueError:
            pass
        self._error(HTTPStatus.BAD_REQUEST, "invalid_input", "Введите текст длиной от 1 до 4000 символов.")
        return None

    def _json(self, status, data, location=None, *, retry_after=None):
        self.respond(status, "application/json", json.dumps(data, ensure_ascii=False),
                     location=location, retry_after=retry_after)

    def _require_operator(self):
        expected = getattr(self.server, "operator_token", None)
        if expected is None:
            return True
        headers = self.headers.get_all("Authorization", [])
        if len(headers) == 1:
            scheme, _, token = headers[0].partition(" ")
            if scheme.casefold() == "basic" and compare_digest(token.encode("latin-1"), expected):
                return True
        body = json.dumps({"code": "operator_auth_required", "message": "Войдите как оператор."}, ensure_ascii=False)
        self.respond(HTTPStatus.UNAUTHORIZED, "application/json", body, authenticate=True)
        return False

    def _error(self, status, code, message, *, retry_after=None):
        self._json(status, {"code": code, "message": message}, retry_after=retry_after)

    def _invalid_query(self):
        self._error(HTTPStatus.BAD_REQUEST, "invalid_input", "Проверьте очередь и укажите лимит от 1 до 100.")

    def _missing_decision(self):
        self._error(HTTPStatus.NOT_FOUND, "not_found", "Разбор или подтверждённое решение не найдено.")

    def _storage_error(self):
        self._error(HTTPStatus.SERVICE_UNAVAILABLE, "storage_unavailable", "Не удалось обратиться к учебному хранилищу.")

    def _unknown_route(self):
        self.respond(HTTPStatus.NOT_FOUND, "application/json", '{"error":"not found"}')

    def respond(self, status, content_type, body, location=None, *, retry_after=None, authenticate=False):
        payload = body.encode("utf-8")
        self.response_status = status
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if trace_id := getattr(self, "trace_id", None):
            self.send_header("X-Trace-ID", trace_id)
        if location is not None:
            self.send_header("Location", location)
        if retry_after is not None:
            self.send_header("Retry-After", str(retry_after))
        if authenticate:
            self.send_header("WWW-Authenticate", 'Basic realm="Staging operator", charset="UTF-8"')
        self.end_headers()
        self.wfile.write(payload)


def create_server(host, port, database, generator=None, *, knowledge_path=None, operation_pilot=False):
    operator_token = None
    if password_path := os.environ.get("APP_OPERATOR_PASSWORD_FILE"):
        password = Path(password_path).read_text(encoding="utf-8").strip()
        if len(password) < 24 or not password.isascii() or not password.isprintable():
            raise ValueError("The operator password must contain at least 24 printable ASCII characters.")
        operator_token = b64encode(f"operator:{password}".encode("ascii"))
    endpoint = os.environ.get("APP_OTLP_ENDPOINT")
    telemetry = Telemetry(endpoint) if endpoint else None
    request_capacity = int(os.environ.get("APP_ANALYSES_PER_MINUTE", "0"))
    request_limit = WindowBudget(request_capacity, "request_rate_limited") if request_capacity else None
    if generator is None:
        prompt_variant = os.environ.get("APP_PROMPT_VARIANT", "A")
        if prompt_variant not in VARIANTS:
            raise ValueError(f"Unknown APP_PROMPT_VARIANT {prompt_variant!r}. Expected A or B.")
        token_capacity = int(os.environ.get("APP_TOKENS_PER_MINUTE", "0"))
        token_budget = None
        if token_capacity:
            context_tokens = int(os.environ["APP_GENERATOR_CONTEXT_TOKENS"])
            if context_tokens <= 0:
                raise ValueError("APP_GENERATOR_CONTEXT_TOKENS must be positive")
            token_budget = WindowBudget(token_capacity, "token_budget_exhausted",
                                       reservation=context_tokens + TOKEN_LIMIT)
        traces = TraceLog(
            os.environ.get("APP_TRACE_PATH", Path(database).with_name("llm-traces.jsonl")),
            capture_payloads=os.environ.get("APP_TRACE_PAYLOADS") == "1",
            observe_attempt=telemetry.record_model_attempt if telemetry else None,
        )
        generator = BaselineGenerator(
            os.environ.get("APP_GENERATOR_URL", DEFAULT_URL),
            os.environ.get("APP_GENERATOR_MODEL", MODEL_ID),
            float(os.environ.get("APP_GENERATOR_TIMEOUT", "7")),
            traces,
            token_budget=token_budget,
            system_prompt=VARIANTS[prompt_variant],
            approved_text_only=os.environ.get("APP_APPROVED_DRAFTS_ONLY") == "1",
            cache_approved_drafts=os.environ.get("APP_CACHE_APPROVED_DRAFTS") == "1",
        )
    store = Store(
        database, generator,
        knowledge_timeout_ms=int(os.environ.get("APP_KNOWLEDGE_TIMEOUT_MS", "250")),
        observe_knowledge=telemetry.record_knowledge_lookup if telemetry else None,
        operation_pilot=operation_pilot,
    )
    store.initialize(Path(knowledge_path or os.environ.get("APP_KNOWLEDGE_PATH", KNOWLEDGE_PATH)))
    server = ThreadingHTTPServer((host, port), Handler)
    server.store = store
    server.telemetry = telemetry
    server.request_limit = request_limit
    server.operator_token = operator_token
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--database", type=Path, default=os.environ.get("APP_DB_PATH", ROOT / ".local/triage.sqlite3"))
    args = parser.parse_args()
    with create_server(args.host, args.port, args.database) as server:
        print(f"Serving on http://{args.host}:{server.server_port}", flush=True)
        server.serve_forever()
