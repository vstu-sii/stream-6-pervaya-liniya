"""Local telemetry for calls to the baseline model."""

import json
import logging
import threading
from pathlib import Path


class TraceLog:
    def __init__(self, path, *, capture_payloads=False, observe_attempt=None):
        self.path = Path(path)
        self.capture_payloads = capture_payloads
        self.observe_attempt = observe_attempt
        self.lock = threading.Lock()

    def record(self, event, messages, response):
        row = dict(event)
        if self.capture_payloads:
            row["messages"] = messages
            row["response"] = response
        line = json.dumps(row, ensure_ascii=True) + "\n"
        try:
            with self.lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as file:
                    file.write(line)
        except OSError:
            logging.getLogger(__name__).exception("Trace file unavailable: %s", json.dumps(event))
        if self.observe_attempt is not None:
            self.observe_attempt(event)
