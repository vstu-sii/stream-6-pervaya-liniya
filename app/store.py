"""SQLite storage for analyses and confirmed queue cards."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from app.operation_pilot import plan_operation
from app.triage import select_source
from ml.models.baseline import GenerationError
from ml.models.draft_details import draft_details
from ml.tools.approved_knowledge import ApprovedKnowledge


ROOT = Path(__file__).resolve().parents[1]
QUEUES = ("first_line", "specialist", "manual_review")
MANUAL_REASONS = {
    "timeout": "Генератор не ответил вовремя.",
    "unavailable": "Генератор недоступен.",
    "invalid_response": "Ответ генератора не прошёл проверку формата.",
    "draft_mismatch": "Черновик не прошёл проверку ключевых деталей.",
    "insufficient_source": "Генератору не хватило сведений для черновика.",
}


def source_for_api(source_id, title, url):
    return {"id": source_id, "title": title, "url": quote(url, safe=":/?#[]@!$&'()*+,;=%")}


class Store:
    def __init__(self, path, generator, *, knowledge_timeout_ms=250, observe_knowledge=None, operation_pilot=False):
        self.path = Path(path)
        self.generator = generator
        self.knowledge_timeout_ms = knowledge_timeout_ms
        self.observe_knowledge = observe_knowledge
        self.operation_pilot = operation_pilot

    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize(self, knowledge_path):
        notes = [
            json.loads(line)
            for line in knowledge_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        self.reference_sources = {note["id"] for note in notes if note.get("response") == "reference"}
        approved = {
            note["id"]: {
                "id": note["id"],
                "title": note.get("title") or ("Работа с дашбордами" if "/visualizations/" in note["source"] else "Поиск"),
                "url": note["source"],
                "excerpt": note["text"],
            }
            for note in notes
        }
        self.knowledge = ApprovedKnowledge(self.path, approved, self.knowledge_timeout_ms, self.observe_knowledge)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            self.initialize_schema(db)
            db.executemany(
                """
                INSERT INTO knowledge_sources (id, title, url, excerpt) VALUES (:id, :title, :url, :excerpt)
                ON CONFLICT(id) DO UPDATE SET title = excluded.title, url = excluded.url, excerpt = excluded.excerpt
                """,
                approved.values(),
            )

    @staticmethod
    def initialize_schema(db):
        schema = (ROOT / "database/schema.sql").read_text(encoding="utf-8")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        old_analyses = version == 0 and db.execute(
            "SELECT 1 FROM sqlite_schema WHERE name = 'analyses' AND type = 'table'"
        ).fetchone()
        if old_analyses:
            # Keep the table name referenced by decisions. Rebuild under one
            # write lock, then check foreign keys before the caller commits.
            db.execute("PRAGMA foreign_keys = OFF")
            schema = """
                CREATE TEMP TABLE previous_analyses AS SELECT * FROM analyses;
                DROP VIEW IF EXISTS queue_entries;
                DROP TABLE analyses;
            """ + schema + """
                INSERT INTO analyses (id, ticket_text, category, outcome, reason, source_id, draft, created_at)
                SELECT id, ticket_text, category, outcome, reason, source_id, draft, created_at FROM previous_analyses;
                DROP TABLE previous_analyses;
            """
        db.executescript("BEGIN IMMEDIATE;\n" + schema)
        if old_analyses and db.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("Queue entries lost their analysis during schema upgrade")
        if version == 0:
            db.execute("PRAGMA user_version = 1")

    def route(self, ticket_text):
        category, source_id = select_source(ticket_text)
        operation = plan_operation(ticket_text, source_id) if self.operation_pilot else None
        if operation is None:
            return category, source_id, operation
        return "search" if operation.source_id else category, operation.source_id, operation

    def add_analysis(self, ticket_text):
        analysis_id = str(uuid4())
        category, source_id, operation = self.route(ticket_text)
        lookup_status, source = self.knowledge.lookup(source_id) if source_id else ("not_found", None)
        draft = None
        if lookup_status == "timeout":
            outcome = "manual_review"
            reason = "База знаний не ответила вовремя. Проверьте статью вручную и запишите следующий шаг."
        elif source is None:
            outcome = "escalate"
            reason = (operation.reason if operation and operation.reason else
                      "Подходящий источник не подтверждён. Укажите, что нужно уточнить специалисту.")
        elif source["id"] in self.reference_sources:
            draft = (operation.draft if operation else
                     draft_details(ticket_text, source["id"], source["excerpt"], prefer_documented=True).excerpt)
            outcome = "draft_reply"
            reason = "Сверьте инструкцию со статьёй. После подтверждения карточка появится в очереди «Первая линия»."
        else:
            try:
                if operation:
                    draft = self.generator.draft(analysis_id, ticket_text, source["id"], source["excerpt"],
                                                 approved_draft=operation.draft)
                else:
                    draft = self.generator.draft(analysis_id, ticket_text, source["id"], source["excerpt"])
            except GenerationError as error:
                outcome = "manual_review"
                reason = (
                    f"{MANUAL_REASONS[error.status]} Ссылка сохранена. Запишите следующий шаг. "
                    "После подтверждения карточка появится в очереди «Ручной разбор»."
                )
            else:
                outcome = "draft_reply"
                reason = "Сверьте черновик со статьёй. После подтверждения карточка появится в очереди «Первая линия»."
        with closing(self.connect()) as db, db:
            db.execute(
                """
                INSERT INTO analyses (id, ticket_text, category, outcome, reason, source_id, draft)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (analysis_id, ticket_text, category, outcome, reason, source["id"] if source else None, draft),
            )
        result = {"id": analysis_id, "category": category, "outcome": outcome, "reason": reason}
        if source is not None:
            result["source"] = source_for_api(source["id"], source["title"], source["url"])
        if draft is not None:
            result["draft"] = draft
        return result

    @staticmethod
    def _card(row):
        card = dict(row)
        source_id = card.pop("source_id")
        source_title = card.pop("source_title")
        source_url = card.pop("source_url")
        if source_id is not None:
            card["source"] = source_for_api(source_id, source_title, source_url)
        return card

    def get_decision(self, analysis_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM queue_entries WHERE analysis_id = ?", (analysis_id,)).fetchone()
        return self._card(row) if row is not None else None

    def confirm(self, analysis_id, note):
        with closing(self.connect()) as db, db:
            result = db.execute(
                """
                INSERT INTO decisions (analysis_id, note)
                SELECT id, ? FROM analyses WHERE id = ?
                ON CONFLICT(analysis_id) DO NOTHING
                """,
                (note, analysis_id),
            )
            row = db.execute("SELECT * FROM queue_entries WHERE analysis_id = ?", (analysis_id,)).fetchone()
            return (self._card(row) if row is not None else None), result.rowcount == 1

    def list_decisions(self, queue, limit):
        with closing(self.connect()) as db:
            rows = db.execute(
                """
                SELECT * FROM queue_entries
                WHERE (? IS NULL OR queue = ?)
                ORDER BY confirmed_at DESC, analysis_id DESC
                LIMIT ?
                """,
                (queue, queue, limit),
            ).fetchall()
        return [self._card(row) for row in rows]
