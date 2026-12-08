"""Drive the operator's browser against the real API and a temporary SQLite DB."""

import json
import sys
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

from lab3 import ANALYSES_PATH, DECISIONS_PATH, MODEL_ID, BaselineGenerator, SlowModel, TraceLog
from lab3 import create_server, load_dataset, serve
from lab3_ci import FixtureModel, fixture_reply


QUEUE_LABELS = {
    "first_line": "Первая линия",
    "specialist": "Специалист",
    "manual_review": "Ручной разбор",
}


class OperatorJourneys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cases, workflows, cls.notes = load_dataset("v3")
        cls.cases = {case["id"]: case for case in cases}
        cls.workflows = {case["id"]: case for case in workflows}
        playwright = cls.enterClassContext(sync_playwright())
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def open_app(self, *, generator_timeout=False, replies=None):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.traces = directory / "model.jsonl"
        fixture = ThreadingHTTPServer(
            ("127.0.0.1", 0), SlowModel if generator_timeout else FixtureModel,
        )
        dashboard = self.cases["SM-006"]
        fixture.replies = {dashboard["input"]: fixture_reply(dashboard, self.notes)}
        fixture.replies.update(replies or {})
        model_url = self.enterContext(serve(fixture))
        generator = BaselineGenerator(f"{model_url}/v1/chat/completions", MODEL_ID,
                                      0.15 if generator_timeout else 2, TraceLog(self.traces))
        base = self.enterContext(serve(create_server("127.0.0.1", 0, directory / "queue.sqlite3", generator)))
        page = self.browser.new_page(base_url=base)
        self.addCleanup(page.close)
        page.goto("/")
        expect(page.get_by_role("heading", name="Заявки поддержки")).to_be_visible()
        expect(page.locator("#queue-status")).to_contain_text("Очередь пока пуста")
        return page

    def analyze(self, page, ticket):
        page.get_by_label("Текст заявки").fill(ticket)
        with page.expect_response(lambda response: response.url.endswith(ANALYSES_PATH)
                                  and response.request.method == "POST") as pending:
            page.get_by_role("button", name="Разобрать заявку").click()
        response = pending.value
        self.assertEqual(response.status, 201)
        expect(page.locator("#result")).to_be_visible()
        return response.json()

    def confirm(self, page, note):
        page.locator("#note").fill(note)
        with page.expect_response(lambda response: response.url.endswith("/decision")
                                  and response.request.method == "PUT") as pending:
            page.locator("#confirm").click()
        response = pending.value
        self.assertEqual(response.status, 201)
        expect(page.locator("#saved-panel")).to_be_visible()
        return response.json()

    def check_model_attempts(self, expected):
        traces = self.traces.read_text(encoding="utf-8").splitlines() if self.traces.exists() else []
        self.assertEqual([json.loads(line)["status"] for line in traces], expected)

    def check_saved_journey(self, page, case_id, *, queue, outcome, button, note, model_attempts):
        case = self.cases[case_id]
        analysis = self.analyze(page, case["input"])
        self.assertEqual(analysis["outcome"], outcome)
        self.assertEqual(page.request.get(f"{ANALYSES_PATH}/{analysis['id']}/decision").status, 404)
        cards = page.locator("#queue-items .queue-card")
        expect(cards).to_have_count(0)
        expect(page.locator("#destination")).to_have_text(QUEUE_LABELS[queue])
        expect(page.locator("#confirm")).to_have_text(button)
        if case["source"]:
            link = page.locator("#result-source a")
            expect(link).to_be_visible()
            self.assertEqual(unquote(link.get_attribute("href")), case["source"])
        else:
            expect(page.locator("#source-row")).to_be_hidden()
        expected_draft = fixture_reply(case, self.notes) if outcome == "draft_reply" else ""
        expect(page.locator("#note")).to_have_value(expected_draft)

        card = self.confirm(page, note)
        self.assertEqual((card["analysis_id"], card["queue"]), (analysis["id"], queue))
        self.assertEqual(card.get("source"), analysis.get("source"))
        page.reload()
        expect(cards).to_have_count(1)
        page.locator(f'#queue-filters [data-queue="{queue}"]').click()
        expect(cards).to_have_count(1)
        cards.first.click()
        expect(page.locator("#saved-ticket")).to_have_text(case["input"])
        expect(page.locator("#saved-queue")).to_have_text(QUEUE_LABELS[queue])
        expect(page.locator("#saved-note")).to_have_text(note)
        if case["source"]:
            self.assertEqual(unquote(page.locator("#saved-source a").get_attribute("href")), case["source"])
        else:
            expect(page.locator("#saved-source-row")).to_be_hidden()
        self.check_model_attempts(model_attempts)

    def test_uc01_dashboard_draft(self):
        self.check_saved_journey(
            self.open_app(), "SM-006", queue="first_line", outcome="draft_reply", button="Сохранить ответ",
            note="Уточните период во временном фильтре дашборда.", model_attempts=["ok"],
        )

    def test_uc02_escalation_without_source(self):
        self.check_saved_journey(
            self.open_app(), "SM-008", queue="specialist", outcome="escalate", button="Передать специалисту",
            note="Запросить текст запроса, период и источник.", model_attempts=[],
        )

    def test_uc03_model_timeout(self):
        self.check_saved_journey(
            self.open_app(generator_timeout=True), "SM-001", queue="manual_review", outcome="manual_review",
            button="Сохранить на ручной разбор", note="Сверить настройку периода по статье.",
            model_attempts=["timeout"],
        )

    def test_sm073_draft_without_filter_token_is_hidden(self):
        ticket = self.cases["SM-073"]["input"]
        page = self.open_app(replies={ticket: "Подставьте фильтр в запрос и проверьте обновление панели."})
        self.check_saved_journey(
            page, "SM-073", queue="manual_review", outcome="manual_review", button="Сохранить на ручной разбор",
            note="Сверить токен $team_code$ по статье.", model_attempts=["draft_mismatch"],
        )

    def check_workflow(self, page, workflow_id):
        for step in self.workflows[workflow_id]["steps"]:
            with self.subTest(step=step["action"]):
                if step["action"] == "analyze":
                    self.analyze(page, self.cases[step["ticket"]]["input"])
                elif step["action"] == "edit":
                    page.get_by_label("Текст заявки").fill(self.cases[step["ticket"]]["input"])
                elif step["action"] == "confirm":
                    self.confirm(page, "Уточнить данные по заявке.")
                else:
                    ticket = page.get_by_label("Текст заявки").input_value()
                    page.get_by_role("button", name="Не сохранять").click()
                    expect(page.get_by_label("Текст заявки")).to_have_value(ticket)
                expected = step["expected"]
                result = expect(page.locator("#result"))
                if expected["result_visible"]:
                    result.to_be_visible()
                else:
                    result.to_be_hidden()
                    expect(page.locator("#confirm")).to_be_hidden()
                cards = expected["saved_cards"]
                expect(page.locator("#queue-items .queue-card")).to_have_count(len(cards))
                stored = page.request.get(DECISIONS_PATH)
                self.assertEqual(stored.status, 200)
                self.assertEqual(
                    [(row["ticket_text"], row["queue"]) for row in stored.json()],
                    [(self.cases[row["ticket"]]["input"], row["queue"]) for row in cards],
                )

    def test_sm041_edit_invalidates_old_analysis(self):
        self.check_workflow(self.open_app(), "SM-041")
        self.check_model_attempts(["ok"])

    def test_sm042_discard_keeps_draft_out_of_queue(self):
        self.check_workflow(self.open_app(generator_timeout=True), "SM-042")
        self.check_model_attempts(["timeout"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
