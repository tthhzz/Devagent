# RateLimiter test completion

Add unittest coverage without modifying `rate_limit.py` and without sleeping.
Cover the first allowed calls, rejection when the limit is reached, a call at
exactly the window boundary, independent keys, invalid constructor arguments,
and a clock moving backwards. The injected clock makes tests deterministic.
