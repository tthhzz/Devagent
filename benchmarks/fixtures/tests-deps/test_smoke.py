import unittest
from dependencies import topological_order


class SmokeTest(unittest.TestCase):
    def test_chain(self):
        self.assertEqual(topological_order({"b": ["a"], "a": []}), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
