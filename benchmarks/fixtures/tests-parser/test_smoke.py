import unittest
from parser import parse_assignment


class SmokeTest(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(parse_assignment("A=1"), ("A", "1"))


if __name__ == "__main__":
    unittest.main()
