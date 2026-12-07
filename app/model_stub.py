"""Health check for the generator container in the design-stage scaffold."""

from http import HTTPStatus
from http.server import ThreadingHTTPServer
from urllib.parse import urlsplit

from app.server import Handler


class ModelStubHandler(Handler):
    def do_GET(self):
        if urlsplit(self.path).path == "/health":
            super().do_GET()
        else:
            self.respond(HTTPStatus.NOT_FOUND, "application/json", '{"error":"not found"}')

    def do_POST(self):
        self.send_error(HTTPStatus.NOT_IMPLEMENTED)

    do_PUT = do_POST


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8000), ModelStubHandler) as server:
        server.serve_forever()
