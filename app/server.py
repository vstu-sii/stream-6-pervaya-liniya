"""HTTP stub for the first lab."""

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


HOME = """<!doctype html>
<html lang="ru">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Первая линия</title>
<style>
body { max-width: 42rem; margin: 4rem auto; padding: 0 1.5rem; font: 1.125rem/1.55 system-ui, sans-serif; }
h1 { line-height: 1.15; } p { max-width: 36rem; }
</style></head>
<body><main><h1>Первая линия</h1><p>Учебный помощник по разбору обращений о поиске и дашбордах Smart Monitor.</p>
<p>Тестовая страница лабораторной № 1. Сервис обработки заявок появится в прототипе.</p></main></body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            self.respond(HTTPStatus.OK, "text/html; charset=utf-8", HOME)
        elif path == "/health":
            self.respond(HTTPStatus.OK, "application/json", '{"status":"ok"}')
        else:
            self.respond(HTTPStatus.NOT_FOUND, "application/json", '{"error":"not found"}')

    def respond(self, status, content_type, body):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        print(f"Serving on http://{args.host}:{args.port}", flush=True)
        server.serve_forever()
