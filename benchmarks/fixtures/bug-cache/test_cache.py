import unittest

from cache import TTLCache


class ExistingCacheTests(unittest.TestCase):
    def test_round_trip(self):
        cache = TTLCache(10)
        cache.set("x", 1)
        self.assertEqual(cache.get("x"), 1)


if __name__ == "__main__":
    unittest.main()
