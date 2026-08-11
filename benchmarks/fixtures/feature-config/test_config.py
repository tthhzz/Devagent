import unittest

from config import AppConfig


class ExistingConfigTests(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(AppConfig.from_mapping({"port": 9000}).port, 9000)


if __name__ == "__main__":
    unittest.main()
