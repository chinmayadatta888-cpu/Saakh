import unittest

from app.extract import schema, system


class ExtractSchemaTests(unittest.TestCase):
    def test_purchase_fields_include_quantity_and_unit(self):
        purchase = schema["properties"]["spent"]["items"]
        self.assertEqual(set(purchase["required"]), {"item", "quantity", "unit", "amount"})
        self.assertIn("null", purchase["properties"]["quantity"]["type"])
        self.assertIn("null", purchase["properties"]["unit"]["type"])

    def test_prompt_covers_tamil_telugu_english_number_words_and_nulls(self):
        for phrase in ("Tamil", "Telugu", "English", "nooru", "irunooru", "aayiram",
                       "vanda", "rendu vandalu", "veyyi", "hundred", "thousand", "null"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, system)

    def test_append_only_dues_payment_is_a_fact_type(self):
        self.assertIn("dues_paid", schema["required"])
        payment = schema["properties"]["dues_paid"]["items"]
        self.assertEqual(set(payment["required"]), {"person", "amount"})
        self.assertIn("prior debt", system)


if __name__ == "__main__":
    unittest.main()
