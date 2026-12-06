"""HTTP server for the support triage MVP."""

import argparse
import json
import os
import re
import sqlite3
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from app.store import QUEUES, ROOT, Store
from ml.models.baseline import DEFAULT_URL, MODEL_ID, BaselineGenerator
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
KNOWLEDGE_PATH = ROOT / "data/knowledge/lab3.jsonl"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/health":
            self.respond(HTTPStatus.OK, "application/json", '{"status":"ok"}')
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
                    self._json(HTTPStatus.OK, decision)
            else:
                self._unknown_route()
        except sqlite3.Error:
            self._storage_error()

    def do_POST(self):
        if urlsplit(self.path).path != ANALYSES_PATH:
            self._unknown_route()
            return
        text = self._read_text("ticket_text")
        if text is not None:
            try:
                self._json(HTTPStatus.CREATED, self.server.store.add_analysis(text))
            except sqlite3.Error:
                self._storage_error()

    def do_PUT(self):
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

    def _json(self, status, data, location=None):
        self.respond(status, "application/json", json.dumps(data, ensure_ascii=False), location=location)

    def _error(self, status, code, message):
        self._json(status, {"code": code, "message": message})

    def _invalid_query(self):
        self._error(HTTPStatus.BAD_REQUEST, "invalid_input", "Проверьте очередь и укажите лимит от 1 до 100.")

    def _missing_decision(self):
        self._error(HTTPStatus.NOT_FOUND, "not_found", "Разбор или подтверждённое решение не найдено.")

    def _storage_error(self):
        self._error(HTTPStatus.SERVICE_UNAVAILABLE, "storage_unavailable", "Не удалось обратиться к учебному хранилищу.")

    def _unknown_route(self):
        self.respond(HTTPStatus.NOT_FOUND, "application/json", '{"error":"not found"}')

    def respond(self, status, content_type, body, location=None):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if location is not None:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(payload)


def create_server(host, port, database, generator=None, *, knowledge_path=None):
    if generator is None:
        traces = TraceLog(
            os.environ.get("APP_TRACE_PATH", Path(database).with_name("llm-traces.jsonl")),
            capture_payloads=os.environ.get("APP_TRACE_PAYLOADS") == "1",
        )
        generator = BaselineGenerator(
            os.environ.get("APP_GENERATOR_URL", DEFAULT_URL),
            os.environ.get("APP_GENERATOR_MODEL", MODEL_ID),
            float(os.environ.get("APP_GENERATOR_TIMEOUT", "7")),
            traces,
        )
    store = Store(database, generator)
    store.initialize(Path(knowledge_path or os.environ.get("APP_KNOWLEDGE_PATH", KNOWLEDGE_PATH)))
    server = ThreadingHTTPServer((host, port), Handler)
    server.store = store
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
