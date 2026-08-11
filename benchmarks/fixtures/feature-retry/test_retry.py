import unittest

from retry import should_retry


class ExistingRetryTests(unittest.TestCase):
    def test_retryable_status(self):
        self.assertTrue(should_retry(503))
        self.assertFalse(should_retry(400))


if __name__ == "__main__":
    unittest.main()
