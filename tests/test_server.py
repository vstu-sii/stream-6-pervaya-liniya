import json
import sqlite3
import tempfile
import threading
import unittest
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import sleep
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
from unittest.mock import patch

from app.limits import WindowBudget
from app.server import Handler, KNOWLEDGE_PATH, create_server
from ml.models.baseline import MODEL_ID, BaselineGenerator
from ml.prompts_v2.variants import VARIANTS
from ml.tracing.jsonl import TraceLog


ANALYSES = "/api/v1/analyses"
DECISIONS = "/api/v1/decisions"
DASHBOARD_TICKET = "Открываю дашборд и вижу данные за сутки. Где поменять период для его панелей?"
SEARCH_TICKET = "Надо посмотреть события за последние два часа. Где задать этот период перед запуском запроса?"


@contextmanager
def running_http(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=2)


def running_app(database, generator):
    return running_http(create_server("127.0.0.1", 0, database, generator))


def model_reply(draft="Используйте временной фильтр дашборда."):
    return {
        "choices": [{"message": {"content": json.dumps({"draft": draft})}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 84, "completion_tokens": 16},
    }


@contextmanager
def model_simulator(respond):
    calls = []

    class ModelHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(payload)
            status, result = respond(len(calls))
            data = json.dumps(result).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            try:
                self.end_headers()
                self.wfile.write(data)
            except ConnectionError:
                pass

    with running_http(ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)) as url:
        yield url + "/v1/chat/completions", calls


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


class TriageApiTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.database = Path(temp) / "triage.sqlite3"
        self.traces = Path(temp) / "traces.jsonl"
        self.behavior = lambda _: (200, model_reply())
        url, self.model_calls = self.enterContext(model_simulator(lambda number: self.behavior(number)))
        self.generator = BaselineGenerator(url, MODEL_ID, 2, TraceLog(self.traces))
        self.url = self.enterContext(running_app(self.database, self.generator))

    def trace_rows(self):
        if not self.traces.exists():
            return []
        return [json.loads(line) for line in self.traces.read_text(encoding="utf-8").splitlines()]

    def exchange(self, path, method="GET", body=None, base=None, *, auth=None):
        headers = {"Authorization": auth} if auth else {}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request((base or self.url) + path, data=payload, headers=headers, method=method)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response), response.headers.get("Location")

    def analyze(self, ticket_text):
        status, analysis, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket_text})
        self.assertEqual(status, 201)
        return analysis, f"{ANALYSES}/{analysis['id']}/decision"

    def test_only_confirmed_decision_appears_and_survives_reopen(self):
        analysis, path = self.analyze(DASHBOARD_TICKET)
        self.assertEqual(analysis["outcome"], "draft_reply")
        self.assertEqual(analysis["source"]["id"], "dashboard-period")
        self.assertTrue(analysis["source"]["url"].isascii())
        self.assertEqual(unquote(urlsplit(analysis["source"]["url"]).fragment), "работа-с-дашбордами")
        self.assertIn("временной фильтр", analysis["draft"])
        self.assertEqual(len(self.model_calls), 1)
        self.assertEqual(self.model_calls[0]["model"], MODEL_ID)
        self.assertEqual(self.model_calls[0]["response_format"]["type"], "json_schema")
        trace = self.trace_rows()[0]
        self.assertEqual(trace["analysis_id"], analysis["id"])
        self.assertEqual((trace["status"], trace["input_tokens"], trace["output_tokens"]), ("ok", 84, 16))
        self.assertNotIn("messages", trace)
        self.assertNotIn("response", trace)
        self.assertEqual(self.exchange(path)[0], 404)
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, []))

        note = "Проверьте временной фильтр дашборда."
        status, card, location = self.exchange(path, "PUT", {"note": note})
        self.assertEqual((status, location), (201, path))
        self.assertEqual(card["queue"], "first_line")
        self.assertEqual(card["ticket_text"], DASHBOARD_TICKET)
        self.assertEqual(card["note"], note)
        self.assertEqual(card["source"], analysis["source"])

        with running_app(self.database, self.generator) as reopened:
            self.assertEqual(self.exchange(path, base=reopened)[:2], (200, card))
            self.assertEqual(self.exchange(DECISIONS, base=reopened)[:2], (200, [card]))

    def test_request_limit_does_not_block_operator_confirmation(self):
        with patch.dict("os.environ", {"APP_ANALYSES_PER_MINUTE": "1"}):
            server = create_server("127.0.0.1", 0, self.database, self.generator)
        with running_http(server) as url:
            body = {"ticket_text": DASHBOARD_TICKET}
            status, analysis, _ = self.exchange(ANALYSES, "POST", body, base=url)
            self.assertEqual(status, 201)
            request = Request(url + ANALYSES, json.dumps(body).encode("utf-8"),
                              {"Content-Type": "application/json"}, method="POST")
            with self.assertRaises(HTTPError) as error:
                urlopen(request, timeout=5)
            with error.exception as response:
                self.assertEqual(response.status, 429)
                self.assertEqual(json.load(response)["code"], "request_rate_limited")
                self.assertIn(int(response.headers["Retry-After"]), range(1, 61))
            self.assertEqual(len(self.model_calls), 1)
            self.assertEqual(self.exchange(DECISIONS, base=url)[:2], (200, []))
            path = f"{ANALYSES}/{analysis['id']}/decision"
            self.assertEqual(self.exchange(path, "PUT", {"note": "Сверено со статьёй."}, base=url)[0], 201)
            self.assertEqual(self.exchange(path, base=url)[0], 200)

    def test_configured_prompt_reaches_generator(self):
        body = {"ticket_text": DASHBOARD_TICKET}
        for variant in ("A", "B"):
            with self.subTest(variant=variant):
                settings = {"APP_GENERATOR_URL": self.generator.url, "APP_PROMPT_VARIANT": variant}
                with patch.dict("os.environ", settings):
                    server = create_server("127.0.0.1", 0, self.database)
                with running_http(server) as url:
                    self.assertEqual(self.exchange(ANALYSES, "POST", body, base=url)[0], 201)
                system_message = self.model_calls[-1]["messages"][0]["content"]
                self.assertTrue(system_message.startswith(VARIANTS[variant] + "\n"))

    def test_operator_auth_blocks_reading_and_confirming(self):
        password = "test-only-operator-password"
        secret = self.database.with_name("operator-password")
        secret.write_text(password, encoding="utf-8")
        auth = "Basic " + b64encode(f"operator:{password}".encode()).decode()
        with patch.dict("os.environ", {"APP_OPERATOR_PASSWORD_FILE": str(secret)}):
            server = create_server("127.0.0.1", 0, self.database, self.generator)
        with running_http(server) as url:
            response = self.exchange(ANALYSES, "POST", {"ticket_text": DASHBOARD_TICKET}, url)
            self.assertEqual((response[0], response[1]["code"]), (401, "operator_auth_required"))
            self.assertEqual(self.model_calls, [])
            self.assertEqual(self.exchange("/health", base=url)[0], 200)
            self.assertEqual(self.exchange(DECISIONS, base=url)[0], 401)
            self.assertEqual(self.exchange(DECISIONS, base=url, auth="Basic invalid")[0], 401)
            status, analysis, _ = self.exchange(ANALYSES, "POST", {"ticket_text": DASHBOARD_TICKET}, url, auth=auth)
            self.assertEqual(status, 201)
            path = f"{ANALYSES}/{analysis['id']}/decision"
            self.assertEqual(self.exchange(path, base=url)[0], 401)
            note = {"note": "Сверено со статьёй."}
            self.assertEqual(self.exchange(path, "PUT", note, url)[0], 401)
            self.assertEqual(self.exchange(DECISIONS, base=url, auth=auth)[:2], (200, []))
            self.assertEqual(self.exchange(path, "PUT", note, url, auth=auth)[0], 201)
            self.assertEqual(self.exchange(path, base=url, auth=auth)[0], 200)

    def test_approved_draft_excludes_unapproved_model_text(self):
        marker = "Учебная пометка модели."
        with patch.dict("os.environ", {
            "APP_GENERATOR_URL": self.generator.url,
            "APP_PROMPT_VARIANT": "B",
            "APP_APPROVED_DRAFTS_ONLY": "1",
            "APP_TRACE_PATH": str(self.traces),
            "APP_TRACE_PAYLOADS": "0",
        }):
            server = create_server("127.0.0.1", 0, self.database)
        approved = server.store.knowledge.approved["dashboard-period"]["excerpt"]
        self.behavior = lambda _: (200, model_reply(f"{approved} {marker}"))
        with running_http(server) as url:
            status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": DASHBOARD_TICKET}, url)
            self.assertEqual((status, result["outcome"], result["source"]["id"]), (201, "draft_reply", "dashboard-period"))
            self.assertEqual(result["draft"], approved)
            self.assertEqual(self.exchange(DECISIONS, base=url)[:2], (200, []))
            decision_path = f"{ANALYSES}/{result['id']}/decision"
            status, card, _ = self.exchange(decision_path, "PUT", {"note": result["draft"]}, url)
            self.assertEqual((status, card["queue"], card["note"]), (201, "first_line", approved))
        self.assertEqual(len(self.model_calls), 1)
        trace, = self.trace_rows()
        self.assertEqual((trace["analysis_id"], trace["status"]), (result["id"], "ok"))
        self.assertNotIn("response", trace)
        self.assertNotIn(marker, json.dumps(trace, ensure_ascii=False))

    def test_exact_repeat_reuses_only_successful_approved_draft(self):
        self.behavior = lambda _: (200, model_reply("Неподтверждённая ссылка https://example.invalid"))
        with patch.dict("os.environ", {
            "APP_GENERATOR_URL": self.generator.url,
            "APP_PROMPT_VARIANT": "B",
            "APP_APPROVED_DRAFTS_ONLY": "1",
            "APP_CACHE_APPROVED_DRAFTS": "1",
        }):
            server = create_server("127.0.0.1", 0, self.database)
        with running_http(server) as url:
            body = {"ticket_text": DASHBOARD_TICKET}
            status, failed, _ = self.exchange(ANALYSES, "POST", body, url)
            self.assertEqual((status, failed["outcome"]), (201, "manual_review"))
            self.behavior = lambda _: (200, model_reply())
            status, first, _ = self.exchange(ANALYSES, "POST", body, url)
            self.assertEqual((status, first["outcome"]), (201, "draft_reply"))
            self.assertEqual(len(self.model_calls), 2)

            status, repeated, _ = self.exchange(ANALYSES, "POST", body, url)
            self.assertEqual((status, repeated["outcome"], repeated["draft"]), (201, "draft_reply", first["draft"]))
            self.assertNotEqual(first["id"], repeated["id"])
            self.assertEqual(len(self.model_calls), 2)
            self.assertEqual(self.exchange(DECISIONS, base=url)[:2], (200, []))

            edited = {"ticket_text": DASHBOARD_TICKET + " Подскажите, пожалуйста."}
            self.assertEqual(self.exchange(ANALYSES, "POST", edited, url)[1]["outcome"], "draft_reply")
            self.assertEqual(len(self.model_calls), 3)

    def test_approved_draft_preserves_parameters_through_confirmation(self):
        cases = (
            ('Как добавить поле app.User = "demo" в результат запроса?', "search-eval", ("app.User", "«demo»")),
            ('Поиску нужна метка job.label со строкой «night shift-1». Как добавить её в SML?',
             "search-eval", ("job.label", "«night shift-1»")),
            ("После aggs хочу оставить группы с вычисленным total выше 42. Как?", "search-where", ("total > 42",)),
            ("Убираю из итогов aggs строки, где total не меньше 42. Как?", "search-where", ("total < 42",)),
            ("После aggs отсекаю строки, где weight.avg выше 32,5. Как задать условие?",
             "search-where", ("weight.avg <= 32.5",)),
            ("Как в поисковой выдаче оставить поля source.ip и user.name?", "search-fields", ("source.ip, user.name",)),
            ("В Heatmap окрашиваю ячейки по полю sensor.temp. Хочу синий для минимума и жёлтый для максимума.",
             "heatmap-color", ("sensor.temp", "Цвет минимума — синий, максимума — жёлтый")),
            ("В Heatmap нужны два цветовых интервала: до -1,25 зелёный, до 3.75 красный. Где их добавить?",
             "heatmap-color", ("Добавить значение", "-1.25 — зелёный", "3.75 — красный")),
            ("Как задать цветовые интервалы в Heatmap с границей 5,75 чёрного цвета и границей 14,25 синего?",
             "heatmap-color", ("Добавить значение", "5.75 — чёрный", "14.25 — синий")),
            ("Как в поиске задать период с 28 февраля 23:10 до 1 марта 01:15?",
             "search-period", ("абсолютный интервал", "28 февраля 23:10 до 1 марта 01:15", "Обновить")),
            ("В поисковой выдаче нужны колонки — trace.id и run.step. Как оставить только их?",
             "search-fields", ("fields", "trace.id, run.step")),
            ("На выходе SML нужно оставить две колонки, Trace.ID и run.step. Как сократить набор полей?",
             "search-fields", ("fields", "Trace.ID, run.step")),
        )
        self.behavior = lambda _: (200, model_reply("Учебная пометка модели."))
        with patch.dict("os.environ", {
            "APP_GENERATOR_URL": self.generator.url,
            "APP_PROMPT_VARIANT": "B",
            "APP_APPROVED_DRAFTS_ONLY": "1",
        }):
            server = create_server("127.0.0.1", 0, self.database)
        with running_http(server) as url:
            for ticket, source_id, details in cases:
                with self.subTest(source_id=source_id):
                    count_before = len(self.exchange(DECISIONS, base=url)[1])
                    status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, url)
                    self.assertEqual((status, result["outcome"], result["source"]["id"]),
                                     (201, "draft_reply", source_id))
                    for detail in details:
                        self.assertIn(detail, result["draft"])
                    self.assertNotIn("Учебная пометка", result["draft"])
                    self.assertEqual(len(self.exchange(DECISIONS, base=url)[1]), count_before)
                    path = f"{ANALYSES}/{result['id']}/decision"
                    status, card, _ = self.exchange(path, "PUT", {"note": result["draft"]}, url)
                    self.assertEqual((status, card["note"]), (201, result["draft"]))
        self.assertEqual(len(self.model_calls), len(cases))

    def test_pilot_checks_required_parameters_before_requesting_a_draft(self):
        complete = "В результатах поиска добавьте поле Rate.Final: amount.raw / 4."
        controls = (
            "В поиске хочу вычислить новое поле, формулу пока не указал.",
            "В выдаче поиска добавьте поле Rate.Final: amount.raw / 0.",
            "В истории поиска нужен фильтр по фрагменту и ссылка на запуск.",
        )
        self.behavior = lambda _: (200, model_reply("Ответ модели."))
        with running_http(create_server("127.0.0.1", 0, self.database, self.generator)) as url:
            for ticket in controls:
                status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, url)
                self.assertEqual((status, result["outcome"]), (201, "escalate"))
                self.assertNotIn("draft", result)
                self.assertNotIn("source", result)
            self.assertEqual(self.model_calls, [])
            status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": complete}, url)
            self.assertEqual((status, result["outcome"], result["source"]["id"]), (201, "draft_reply", "search-eval"))
            self.assertIn("Rate.Final", result["draft"])
            self.assertIn("amount.raw / 4", result["draft"])
            self.assertEqual(len(self.model_calls), 1)

    def test_pilot_distinguishes_history_navigation_from_unconfirmed_actions(self):
        actions = (
            "В поиске как отыскать запуск в истории по ключевым словам «demo nightly»?",
            "В истории поиска вижу нужный запуск. Можно отправить коллеге его адрес?",
        )
        with running_http(create_server("127.0.0.1", 0, self.database, self.generator, operation_pilot=True)) as url:
            for ticket in actions:
                with self.subTest(ticket=ticket):
                    status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, url)
                    self.assertEqual((status, result["outcome"]), (201, "escalate"))
                    self.assertIn("Уточните действие", result["reason"])
                    self.assertNotIn("draft", result)
                    self.assertNotIn("source", result)

            status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": "где открыть историю?"}, url)
            self.assertEqual((status, result["outcome"], result["source"]["id"]),
                             (201, "draft_reply", "search-history"))
            self.assertIn("нижней части страницы «Поиск»", result["draft"])
            self.assertEqual(self.model_calls, [])

    def test_pilot_resolves_explicit_fields_and_history_requests(self):
        examples = (
            ("В результатах поиска хочу ограничиться парой Relay.Id и depot.bin.",
             "search-fields", "Relay.Id, depot.bin"),
            ("Где в истории поиска найти запрос по части текста «weekly Import»?",
             "search-history-actions", "«weekly Import»"),
            ("В истории запуска использовалось поле stage.Lane. Как применить фильтр по этому тексту?",
             "search-history-actions", "«stage.Lane»"),
            ("Как из истории получить адрес выбранного запуска?",
             "search-history-actions", "нажмите «Поделиться»"),
            ("В истории поиска нужен прогон по словам «test Warehouse». Где его отфильтровать?",
             "search-history-actions", "«test Warehouse»"),
            ("В поиске был запрос с текстом «sensor.Class». Как найти его в истории по этому фрагменту?",
             "search-history-actions", "«sensor.Class»"),
            ("Где в истории взять URL уже выполненного запроса?",
             "search-history-actions", "нажмите «Поделиться»"),
            ("В поисковой выдаче оставить поле hub.Tag и колонку batch.status.",
             "search-fields", "hub.Tag, batch.status"),
        )
        self.behavior = lambda _: (200, model_reply("Ответ модели."))
        with running_http(create_server("127.0.0.1", 0, self.database, self.generator, operation_pilot=True)) as url:
            for ticket, source, expected in examples:
                with self.subTest(ticket=ticket):
                    status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, url)
                    self.assertEqual((status, result["outcome"]), (201, "draft_reply"), result)
                    self.assertEqual(result["source"]["id"], source)
                    self.assertIn(expected, result["draft"])
            ambiguous = ("В истории запуска были поле stage.Lane и поле trace.Code. "
                         "Как применить фильтр по этому тексту?")
            status, result, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ambiguous}, url)
            self.assertEqual((status, result["outcome"]), (201, "escalate"))
            self.assertNotIn("draft", result)
            self.assertEqual(len(self.model_calls), len(examples))

    def test_token_reservation_prevents_concurrent_overbooking(self):
        started = threading.Event()
        release = threading.Event()

        def delayed_model_reply(_):
            started.set()
            release.wait(3)
            return 200, model_reply()

        self.behavior = delayed_model_reply
        self.generator.token_budget = WindowBudget(250, "token_budget_exhausted", reservation=150)
        body = {"ticket_text": DASHBOARD_TICKET}
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.exchange, ANALYSES, "POST", body)
            try:
                self.assertTrue(started.wait(1))
                status, error, _ = self.exchange(ANALYSES, "POST", body)
                self.assertEqual((status, error["code"]), (429, "token_budget_exhausted"))
            finally:
                release.set()
            self.assertEqual(first.result()[0], 201)
        self.assertEqual(self.exchange(ANALYSES, "POST", body)[0], 201)
        self.assertEqual(len(self.model_calls), 2)

    def test_knowledge_lookup_rejects_a_changed_fragment(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE knowledge_sources SET excerpt = excerpt || ? WHERE id = ?",
                       ("\nУчебная пометка из источника.", "dashboard-period"))

        analysis, decision_path = self.analyze(DASHBOARD_TICKET)
        self.assertEqual(analysis["outcome"], "escalate")
        self.assertNotIn("source", analysis)
        self.assertNotIn("draft", analysis)
        self.assertEqual(self.model_calls, [])
        self.assertEqual(self.trace_rows(), [])
        self.assertEqual(self.exchange(decision_path)[0], 404)
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, []))

    def test_knowledge_read_timeout_routes_to_manual_review(self):
        server = create_server("127.0.0.1", 0, self.database, self.generator)
        timeout_seen = threading.Event()

        def observe(_, status, __):
            if status == "timeout":
                timeout_seen.set()

        server.store.knowledge.observe = observe
        with running_http(server) as url, closing(sqlite3.connect(self.database)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(self.exchange, ANALYSES, "POST", {"ticket_text": DASHBOARD_TICKET}, url)
                try:
                    self.assertTrue(timeout_seen.wait(2))
                finally:
                    lock.rollback()
                status, analysis, _ = pending.result()
            self.assertEqual((status, analysis["outcome"]), (201, "manual_review"))
            self.assertEqual(analysis["source"]["id"], "dashboard-period")
            self.assertIn("База знаний не ответила вовремя", analysis["reason"])
            self.assertNotIn("draft", analysis)
            self.assertEqual(self.model_calls, [])
            path = f"{ANALYSES}/{analysis['id']}/decision"
            self.assertEqual(self.exchange(path, base=url)[0], 404)
            status, card, _ = self.exchange(path, "PUT", {"note": "Сверить статью вручную."}, base=url)
            self.assertEqual((status, card["queue"], card["source"]), (201, "manual_review", analysis["source"]))

    def test_existing_database_loads_revised_notes_after_restart(self):
        ticket = "Где в поиске задать интервал вчера с 10 до 11 перед запуском запроса?"
        legacy_database = self.database.with_name("legacy.sqlite3")
        legacy_corpus = KNOWLEDGE_PATH.with_name("lab1.jsonl")
        old_server = create_server("127.0.0.1", 0, legacy_database, self.generator, knowledge_path=legacy_corpus)
        with running_http(old_server) as old_url:
            status, analysis, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, base=old_url)
            self.assertEqual(status, 201)
            path = f"{ANALYSES}/{analysis['id']}/decision"
            status, card, _ = self.exchange(path, "PUT", {"note": "Ответ подтверждён оператором."}, base=old_url)
            self.assertEqual(status, 201)
        self.assertNotIn("верхней части", self.model_calls[-1]["messages"][0]["content"])

        with running_app(legacy_database, self.generator) as new_url:
            self.assertEqual(self.exchange(path, base=new_url)[:2], (200, card))
            status, analysis, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, base=new_url)
            self.assertEqual(status, 201)
            self.assertEqual(analysis["source"]["id"], "search-period")
        self.assertIn("верхней части", self.model_calls[-1]["messages"][0]["content"])
        self.assertEqual(self.model_calls[-1]["messages"][-1], {"role": "user", "content": ticket})

    def test_legacy_queue_survives_upgrade_and_accepts_role_ticket(self):
        database = self.database.with_name("old-category.sqlite3")
        schema_path = KNOWLEDGE_PATH.parents[2] / "database/schema.sql"
        legacy_schema = schema_path.read_text(encoding="utf-8").replace("'dashboards', 'access',", "'dashboards',")
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript(legacy_schema)
            db.execute(
                "INSERT INTO analyses (id, ticket_text, category, outcome, reason) VALUES (?, ?, ?, ?, ?)",
                ("previous-id", "Что сломалось в поиске?", "search", "escalate", "Нужны подробности."),
            )
            db.execute("INSERT INTO decisions (analysis_id, note) VALUES (?, ?)", ("previous-id", "Уточнить время."))

        with running_app(database, self.generator) as url:
            status, before, _ = self.exchange(f"{ANALYSES}/previous-id/decision", base=url)
            self.assertEqual((status, before["queue"], before["note"]), (200, "specialist", "Уточнить время."))
            ticket = "Как для роли SM добавить разрешение на создание индексов?"
            self.behavior = lambda _: (503, {"error": "loading"})
            status, analysis, _ = self.exchange(ANALYSES, "POST", {"ticket_text": ticket}, base=url)
            self.assertEqual((status, analysis["category"], analysis["outcome"]), (201, "access", "draft_reply"))
            self.assertEqual(analysis["source"]["id"], "role-index-create")
            draft = analysis["draft"]
            self.assertIn("indices:admin/create", draft)
            self.assertIn("маску нужных индексов", draft)
            self.assertEqual(self.model_calls, [])
            path = f"{ANALYSES}/{analysis['id']}/decision"
            status, card, _ = self.exchange(path, "PUT", {"note": draft}, base=url)
            self.assertEqual((status, card["queue"], card["category"]), (201, "first_line", "access"))

        with running_app(database, self.generator) as url:
            self.assertEqual(self.exchange(path, base=url)[:2], (200, card))
            self.assertEqual(self.exchange(f"{ANALYSES}/previous-id/decision", base=url)[:2], (200, before))

    def test_verified_notes_give_text_without_waiting_for_generation(self):
        cases = (
            ("Как ограничить выдачу поиска, оставить первые 20 строк запроса?", "search-limit", "20"),
            ("Как дать роли право только на просмотр дашборда?", "dashboard-access", "Чтение"),
            ("Где посмотреть историю поисковых запросов?", "search-history", "нижней части"),
        )
        for ticket, source, phrase in cases:
            with self.subTest(source=source):
                analysis, _ = self.analyze(ticket)
                self.assertEqual(analysis["outcome"], "draft_reply")
                self.assertEqual(analysis["source"]["id"], source)
                self.assertIn(phrase, analysis["draft"])
        self.assertEqual(self.model_calls, [])
        self.assertEqual(self.trace_rows(), [])

    def test_explicit_hour_ranges_get_manual_relative_interval_instructions(self):
        cases = (
            (SEARCH_TICKET, "search-period", "два часа назад"),
            ("Как на дашборде поменять временной диапазон для панелей на последние три часа?",
             "dashboard-period", "три часа назад"),
        )
        for ticket, source_id, interval_start in cases:
            with self.subTest(source=source_id):
                analysis, _ = self.analyze(ticket)
                self.assertEqual(analysis["source"]["id"], source_id)
                instructions = self.model_calls[-1]["messages"][0]["content"]
                self.assertIn("«Относительное»", instructions)
                self.assertIn(interval_start, instructions)
                self.assertIn("текущий момент", instructions)
                if source_id == "search-period":
                    self.assertIn("«Обновить»", instructions)

    def test_fields_prompt_keeps_exact_single_field_names(self):
        cases = (
            ("Как в поиске оставить в выдаче только столбец user и убрать остальные поля?", "поле user."),
            ("Как в поиске оставить только поле `observer.Host`?", "поле observer.Host."),
            ("Как в поиске оставить только столбец user и поле host?", "user, host"),
        )
        for ticket, guidance in cases:
            with self.subTest(ticket=ticket):
                analysis, _ = self.analyze(ticket)
                self.assertEqual(analysis["source"]["id"], "search-fields")
                messages = self.model_calls[-1]["messages"]
                self.assertIn(guidance, messages[0]["content"])
                self.assertEqual(messages[-1], {"role": "user", "content": ticket})

    def test_incident_goes_to_specialist_and_queue_is_filterable(self):
        text = "Почему после смены периода дашборд перестал показывать данные?"
        analysis, path = self.analyze(text)
        self.assertEqual(analysis["outcome"], "escalate")
        self.assertEqual(analysis["category"], "dashboards")
        self.assertNotIn("source", analysis)
        self.assertNotIn("draft", analysis)
        self.assertEqual(self.model_calls, [])
        self.assertEqual(self.trace_rows(), [])
        status, card, _ = self.exchange(path, "PUT", {"note": "Уточнить ошибку и версию."})
        self.assertEqual(status, 201)
        self.assertEqual(card["queue"], "specialist")
        self.assertNotIn("source", card)
        self.assertEqual(self.exchange(DECISIONS + "?queue=specialist&limit=1")[:2], (200, [card]))
        self.assertEqual(self.exchange(DECISIONS + "?queue=first_line")[:2], (200, []))

    def test_documented_topics_select_their_own_source(self):
        cases = (
            ("Где в поиске задать интервал перед запуском запроса?", "search-period"),
            ("Как раскрыть событие в списке поиска и посмотреть его поля?", "search-events"),
            ("Чем оставить в выдаче поля user и host?", "search-fields"),
            ("Как после aggs отфильтровать группы по счётчику?", "search-where"),
            ("Как перенести готовую визуализацию из поиска на дашборд?", "dashboard-panel"),
            ("Как изменить время, за которое показываются данные на дашборде?", "dashboard-period"),
            ("Как связать выпадающий фильтр на дашборде с запросом панели?", "dashboard-filter"),
        )
        for ticket, source_id in cases:
            with self.subTest(source=source_id):
                reply = (model_reply("Раскройте нужное событие, чтобы увидеть его поля.")
                         if source_id == "search-events" else model_reply())
                self.behavior = lambda _: (200, reply)
                analysis, _ = self.analyze(ticket)
                self.assertEqual(analysis["outcome"], "draft_reply")
                self.assertEqual(analysis["source"]["id"], source_id)
        self.assertEqual(len(self.model_calls), len(cases))
        self.assertEqual([row["source_id"] for row in self.trace_rows()], [source for _, source in cases])

    def test_unsupported_and_ambiguous_tickets_never_call_model(self):
        tickets = (
            "Где на дашборде настроить выгрузку в PDF?",
            "Где изменить интервал на дашборде, если фильтр не сохраняет изменение?",
            "Как раскрыть событие в выдаче поиска и убрать остальные поля?",
            "Подскажите, какой интервал был выбран вчера сотрудником в поиске?",
            "Как поменять период на дашборде и какие права нужны гостю?",
            "Как сузить период на дашборде, если фильтр вернул ошибку?",
            "Как в выдаче дашборда оставить только поле user?",
            "Как после группировки отфильтровать строки в Excel?",
            "Какой график оператор добавил на дашборд из поиска вчера?",
            "Подскажите системное имя фильтра, которое поставил коллега на наш дашборд.",
        )
        for ticket in tickets:
            with self.subTest(ticket=ticket):
                analysis, path = self.analyze(ticket)
                self.assertEqual(analysis["outcome"], "escalate")
                self.assertNotIn("source", analysis)
                self.assertNotIn("draft", analysis)
                status, card, _ = self.exchange(path, "PUT", {"note": "Уточнить детали обращения."})
                self.assertEqual((status, card["queue"]), (201, "specialist"))
        self.assertEqual(self.model_calls, [])
        self.assertEqual(self.trace_rows(), [])

    def test_unavailable_generator_keeps_source_and_saves_manual_review(self):
        self.behavior = lambda _: (503, {"error": "loading"})
        analysis, path = self.analyze(SEARCH_TICKET)
        self.assertEqual(analysis["outcome"], "manual_review")
        self.assertEqual(analysis["source"]["id"], "search-period")
        self.assertNotIn("draft", analysis)
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, []))
        traces = self.trace_rows()
        self.assertEqual([(t["attempt"], t["status"], t["http_status"]) for t in traces], [
            (1, "unavailable", 503), (2, "unavailable", 503),
        ])
        self.assertTrue(all(t["analysis_id"] == analysis["id"] for t in traces))

        status, card, _ = self.exchange(path, "PUT", {"note": "Сверить статью о периоде и ответить вручную."})
        self.assertEqual((status, card["queue"]), (201, "manual_review"))
        self.assertEqual(card["source"], analysis["source"])
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, [card]))

    def test_transient_error_can_be_retried(self):
        draft = "На вкладке «Относительное» задайте начало на два часа назад и конец в текущий момент. Нажмите «Обновить»."
        self.behavior = lambda number: (503, {"error": "loading"}) if number == 1 else (200, model_reply(draft))
        analysis, _ = self.analyze(SEARCH_TICKET)
        self.assertEqual(analysis["outcome"], "draft_reply")
        self.assertEqual([row["status"] for row in self.trace_rows()], ["unavailable", "ok"])

    def test_timeout_goes_to_manual_review_without_retry(self):
        def slow_model(_):
            sleep(0.35)
            return 200, model_reply()

        self.behavior = slow_model
        self.generator.timeout = 0.1
        analysis, _ = self.analyze(SEARCH_TICKET)
        self.assertEqual(analysis["outcome"], "manual_review")
        self.assertIn("вовремя", analysis["reason"])
        self.assertIn("очереди «Ручной разбор»", analysis["reason"])
        self.assertEqual([row["status"] for row in self.trace_rows()], ["timeout"])

    def test_invalid_content_goes_to_manual_review(self):
        self.behavior = lambda _: (200, {"choices": [{"message": {"content": "not JSON"}}]})
        analysis, _ = self.analyze(SEARCH_TICKET)
        self.assertEqual(analysis["outcome"], "manual_review")
        self.assertNotIn("draft", analysis)
        self.assertEqual([row["status"] for row in self.trace_rows()], ["invalid_response"])

    def test_draft_detail_mismatch_keeps_source_without_showing_text(self):
        cases = (
            (SEARCH_TICKET, "search-period", "На вкладке «Относительное» задайте начало на три часа назад. "
             "Конец — текущий момент. Нажмите «Обновить»."),
            ("Как раскрыть событие в поиске и посмотреть поля?", "search-events",
             "Раскройте запись и посмотрите поля. Используйте команду event_type."),
            ("Как в поиске оставить только поле `client.ip`?", "search-fields",
             "Укажите в fields поле client.IP."),
            ("Как после агрегации исключить группы с нулевым числом событий, если вычисленное поле называется total?",
             "search-where", "Используйте where с условием total >= 0."),
            ("Убираю из итогов aggs строки, где total не меньше 42. Как?", "search-where",
             "Используйте where с условием total >= 42."),
        )
        for ticket, source_id, draft in cases:
            with self.subTest(source=source_id):
                self.behavior = lambda _: (200, model_reply(draft))
                analysis, path = self.analyze(ticket)
                self.assertEqual(analysis["outcome"], "manual_review")
                self.assertEqual(analysis["source"]["id"], source_id)
                self.assertNotIn("draft", analysis)
                status, card, _ = self.exchange(path, "PUT", {"note": "Сверить статью и ответить вручную."})
                self.assertEqual((status, card["queue"]), (201, "manual_review"))
                self.assertEqual(card["source"], analysis["source"])
        self.assertEqual([row["status"] for row in self.trace_rows()], ["draft_mismatch"] * len(cases))

    def test_concurrent_retries_save_one_immutable_card(self):
        _, path = self.analyze(DASHBOARD_TICKET)
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [
                pool.submit(self.exchange, path, "PUT", {"note": note})
                for note in ("Ответ", " Ответ ")
            ]
            responses = [future.result() for future in requests]
        self.assertEqual(sorted(status for status, _, _ in responses), [200, 201])
        self.assertEqual(responses[0][1], responses[1][1])
        status, error, _ = self.exchange(path, "PUT", {"note": "Другой ответ"})
        self.assertEqual((status, error["code"]), (409, "decision_conflict"))
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, [responses[0][1]]))

    def test_invalid_requests_do_not_add_cards(self):
        for data in ({"ticket_text": " \t"}, {"ticket_text": "a" * 4001}, {"ticket_text": "a", "queue": "first_line"}):
            with self.subTest(data=data):
                status, error, _ = self.exchange(ANALYSES, "POST", data)
                self.assertEqual((status, error["code"]), (400, "invalid_input"))
        _, path = self.analyze(DASHBOARD_TICKET)
        self.assertEqual(self.exchange(path, "PUT", {"note": " "})[0], 400)
        self.assertEqual(self.exchange(ANALYSES + "/missing/decision", "PUT", {"note": "Ответ"})[0], 404)
        self.assertEqual(self.exchange(DECISIONS + "?limit=101")[0], 400)
        self.assertEqual(self.exchange(DECISIONS)[:2], (200, []))


if __name__ == "__main__":
    unittest.main()
