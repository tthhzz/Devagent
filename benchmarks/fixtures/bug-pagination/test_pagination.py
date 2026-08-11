import unittest

from pagination import paginate


class ExistingPaginationTests(unittest.TestCase):
    def test_second_page(self):
        self.assertEqual(paginate([1, 2, 3, 4, 5, 6], 2, 2), [5, 6])


if __name__ == "__main__":
    unittest.main()
