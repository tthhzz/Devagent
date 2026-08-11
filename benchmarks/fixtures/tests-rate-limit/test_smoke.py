import unittest
from rate_limit import RateLimiter


class SmokeTest(unittest.TestCase):
    def test_first_call(self):
        self.assertTrue(RateLimiter(1, 10, clock=lambda: 0).allow("a"))


if __name__ == "__main__":
    unittest.main()
