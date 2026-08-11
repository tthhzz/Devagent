# Deterministic TTL cache

Fix expiration behavior in `TTLCache`.

- Constructor becomes `TTLCache(ttl_seconds, clock=None)`; default clock is a monotonic clock.
- Injected `clock` is a zero-argument callable used for all timestamps.
- An entry is expired when elapsed time is greater than or equal to TTL.
- `ttl_seconds` must be non-negative or raise `ValueError`.
- Preserve `set` and `get`; `get` returns the supplied default for missing/expired entries.
- Tests must not sleep.
