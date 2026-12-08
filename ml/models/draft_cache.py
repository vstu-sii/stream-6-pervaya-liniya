"""Short-lived approvals for exact repeats of validated model requests."""

from collections import OrderedDict
from threading import Lock
from time import monotonic


class ApprovedDraftCache:
    def __init__(self, *, capacity=128, ttl=300):
        self.capacity = capacity
        self.ttl = ttl
        self.approved = OrderedDict()
        self.hits = 0
        self.lock = Lock()

    def contains(self, key):
        with self.lock:
            expires_at = self.approved.get(key, 0)
            if expires_at <= monotonic():
                self.approved.pop(key, None)
                return False
            self.approved.move_to_end(key)
            self.hits += 1
            return True

    def remember(self, key):
        with self.lock:
            self.approved[key] = monotonic() + self.ttl
            self.approved.move_to_end(key)
            if len(self.approved) > self.capacity:
                self.approved.popitem(last=False)
