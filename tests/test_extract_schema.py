import unittest

from app.extract import schema


class ExtractSchemaTests(unittest.TestCase):
    def test_purchase_fields_include_quantity_and_unit(self):
        purchase = schema["properties"]["spent"]["items"]
        self.assertEqual(set(purchase["required"]), {"item", "quantity", "unit", "amount"})
        self.assertIn("null", purchase["properties"]["quantity"]["type"])
        self.assertIn("null", purchase["properties"]["unit"]["type"])


if __name__ == "__main__":
    unittest.main()
