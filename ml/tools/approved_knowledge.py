"""Read-only lookup of a fragment from the approved knowledge catalog."""

import sqlite3
from contextlib import closing
from pathlib import Path
from time import monotonic, time_ns


class ApprovedKnowledge:
    def __init__(self, path, approved, timeout_ms, observe=None):
        if timeout_ms <= 0:
            raise ValueError("APP_KNOWLEDGE_TIMEOUT_MS must be positive")
        self.uri = Path(path).resolve().as_uri() + "?mode=ro"
        self.approved = approved
        self.timeout = timeout_ms / 1000
        self.observe = observe

    def lookup(self, source_id):
        started = time_ns()
        approved = self.approved.get(source_id) if isinstance(source_id, str) else None
        status, fragment = "not_found", None
        if approved is not None:
            try:
                row = self._read(source_id)
            except TimeoutError:
                status = "timeout"
                fragment = {key: approved[key] for key in ("id", "title", "url")}
            else:
                if row == approved:
                    status, fragment = "ok", row
        if self.observe is not None:
            self.observe(source_id if approved is not None else None, status, started)
        return status, fragment

    def _read(self, source_id):
        deadline = monotonic() + self.timeout
        try:
            with closing(sqlite3.connect(self.uri, uri=True, timeout=self.timeout)) as db:
                db.row_factory = sqlite3.Row
                db.set_progress_handler(lambda: monotonic() >= deadline, 1)
                row = db.execute(
                    "SELECT id, title, url, excerpt FROM knowledge_sources WHERE id = ?", (source_id,),
                ).fetchone()
        except sqlite3.OperationalError as error:
            code = error.sqlite_errorcode & 0xFF
            if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_INTERRUPT}:
                raise TimeoutError("Approved fragment lookup timed out") from error
            raise
        if monotonic() >= deadline:
            raise TimeoutError("Approved fragment lookup timed out")
        return dict(row) if row is not None else None
