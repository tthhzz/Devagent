import unittest

from records import parse_records


class ExistingRecordTests(unittest.TestCase):
    def test_plain_csv(self):
        self.assertEqual(parse_records("name,age\nAda,36"), [{"name": "Ada", "age": "36"}])


if __name__ == "__main__":
    unittest.main()
