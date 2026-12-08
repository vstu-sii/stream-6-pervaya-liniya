"""Process-local limits for the single-instance staging application."""

from math import ceil
from threading import Lock
from time import monotonic


class LimitExceeded(Exception):
    def __init__(self, code, retry_after):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


class WindowBudget:
    def __init__(self, capacity, code, *, reservation=1):
        if not 0 < reservation <= capacity:
            raise ValueError(f"{code}: the minute budget must cover one reservation")
        self.capacity = capacity
        self.code = code
        self.reservation = reservation
        self.lock = Lock()
        self.deadline = 0.0
        self.used = 0

    def reserve(self):
        with self.lock:
            now = monotonic()
            if now >= self.deadline:
                self.deadline = now + 60
                self.used = 0
            if self.used + self.reservation > self.capacity:
                raise LimitExceeded(self.code, ceil(self.deadline - now))
            self.used += self.reservation
            return self.deadline

    def account(self, deadline, input_tokens, output_tokens):
        # A timeout may already have consumed tokens. Keep the reservation
        # unless the model provides both counts.
        if not all(type(count) is int and count >= 0 for count in (input_tokens, output_tokens)):
            return
        with self.lock:
            if deadline == self.deadline:
                self.used += input_tokens + output_tokens - self.reservation
