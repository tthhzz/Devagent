from collections import defaultdict, deque
from time import monotonic


class RateLimiter:
    def __init__(self, max_calls: int, window_seconds: float, clock=None):
        if isinstance(max_calls, bool) or max_calls < 1 or window_seconds <= 0:
            raise ValueError("invalid rate limit")
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self.clock = clock or monotonic
        self._calls = defaultdict(deque)
        self._last_now = None

    def allow(self, key: str) -> bool:
        now = self.clock()
        if self._last_now is not None and now < self._last_now:
            raise ValueError("clock moved backwards")
        self._last_now = now
        calls = self._calls[key]
        while calls and now - calls[0] >= self.window_seconds:
            calls.popleft()
        if len(calls) >= self.max_calls:
            return False
        calls.append(now)
        return True
