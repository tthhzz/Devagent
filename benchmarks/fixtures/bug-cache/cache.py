import time


class TTLCache:
    def __init__(self, ttl_seconds: float):
        self.ttl_seconds = ttl_seconds
        self._values = {}

    def set(self, key, value):
        self._values[key] = (value, time.time())

    def get(self, key, default=None):
        if key not in self._values:
            return default
        value, created = self._values[key]
        if time.time() - created > self.ttl_seconds:
            return default
        return value
