import unittest

from inventory import Inventory


class ExistingInventoryTests(unittest.TestCase):
    def test_single_reservation(self):
        inv = Inventory({"A": 4})
        self.assertEqual(inv.reserve("A", 2), 2)


if __name__ == "__main__":
    unittest.main()
