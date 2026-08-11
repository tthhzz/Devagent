# Retry schedule

Implement `retry_delays(attempts, *, base=1.0, factor=2.0, cap=60.0)` in `retry.py`.

- Return one delay per retry attempt: `min(base * factor ** index, cap)` beginning at index 0.
- `attempts` must be an integer >= 0 (booleans are invalid).
- `base` must be >= 0, `factor` must be >= 1, and `cap` must be >= 0.
- Invalid input raises `ValueError` (or `TypeError` for a non-integer attempts value).
- Return floats and never sleep.
