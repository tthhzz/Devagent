import unittest
from decimal import Decimal

from money import finalize_amount


class ExistingMoneyTests(unittest.TestCase):
    def test_simple_value(self):
        self.assertEqual(finalize_amount("2.50"), Decimal("2.5"))


if __name__ == "__main__":
    unittest.main()
