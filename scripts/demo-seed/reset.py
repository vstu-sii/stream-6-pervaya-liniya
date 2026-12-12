"""Restore the three synthetic cards in the dedicated demo queue."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path


DEMO_DB = Path("/srv/data/demo-queue.sqlite3")


def reset_queue(database: Path, cards: list[dict]) -> None:
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=rw", uri=True)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM decisions")
        db.execute("DELETE FROM analyses")
        db.executemany(
            """
            INSERT INTO analyses (id, ticket_text, category, outcome, reason, source_id, draft, created_at)
            VALUES (:id, :ticket_text, :category, :outcome, 'Учебная заявка для демонстрации',
                    :source_id, CASE WHEN :outcome = 'draft_reply' THEN :note END, :confirmed_at)
            """,
            cards,
        )
        db.executemany(
            "INSERT INTO decisions (analysis_id, note, confirmed_at) VALUES (:id, :note, :confirmed_at)",
            cards,
        )


def main() -> None:
    if os.environ.get("APP_DB_PATH") != str(DEMO_DB):
        raise SystemExit("Сброс доступен только для отдельной базы демо-очереди.")
    cards = json.loads(Path(__file__).with_name("cards.json").read_text(encoding="utf-8"))
    reset_queue(DEMO_DB, cards)
    print(f"Демо-очередь восстановлена: {len(cards)} карточки.")


if __name__ == "__main__":
    main()
