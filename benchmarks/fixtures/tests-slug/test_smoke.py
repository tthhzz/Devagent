import unittest
from slug import slugify


class SmokeTest(unittest.TestCase):
    def test_word(self):
        self.assertEqual(slugify("Hello"), "hello")


if __name__ == "__main__":
    unittest.main()
