import unittest
from decimal import Decimal

from billing import LineItem, subtotal


class BillingExistingTests(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal([LineItem(Decimal("2.50"), 2)]), Decimal("5.00"))


if __name__ == "__main__":
    unittest.main()
