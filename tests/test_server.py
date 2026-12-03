import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import urlopen

from app.server import Handler


class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def test_home(self):
        with urlopen(self.url + "/", timeout=3) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("Первая линия", response.read().decode("utf-8"))

    def test_health(self):
        with urlopen(self.url + "/health", timeout=3) as response:
            self.assertEqual(json.load(response), {"status": "ok"})

    def test_missing_route(self):
        with self.assertRaises(HTTPError) as error:
            urlopen(self.url + "/missing", timeout=3)
        with error.exception as response:
            self.assertEqual(response.code, 404)


if __name__ == "__main__":
    unittest.main()
