import re
import unittest

from app import insight
from app.i18n import LANGUAGES, STRINGS, get_language, get_string


class LocalizedInsightTemplateTests(unittest.TestCase):
    def test_every_rule_and_insufficient_reason_has_native_script_templates(self):
        bases = {
            "input_cost_rise": {"rule": "input_cost_rise", "old_unit_cost": 10,
                "new_unit_cost": 12.5, "rise_pct": 25, "suggested_price_increase_per_unit": 2.5},
            "dues_high": {"rule": "dues_high", "dues": 150, "share_pct": 15},
            "margin_drop": {"rule": "margin_drop", "margin_prev": 3000, "margin_now": -500},
            "none": {"rule": "none"},
            "too_few_days": {"rule": "insufficient_data", "reason": "too_few_days"},
            "different_record_types": {"rule": "insufficient_data", "reason": "different_record_types"},
            "unit_mismatch": {"rule": "insufficient_data", "reason": "unit_mismatch"},
        }
        for rule, basis in bases.items():
            for language, script_range in (("ta-IN", r"[\u0B80-\u0BFF]"), ("te-IN", r"[\u0C00-\u0C7F]")):
                with self.subTest(rule=rule, language=language):
                    text = insight.template_text(basis, language)
                    self.assertRegex(text, script_range)
                    self.assertTrue(insight.text_is_grounded(text, basis))
                    self.assertIsNone(re.search(r"\b(?:one|two|three|hundred|thousand)\b", text, re.I))

    def test_numbers_are_python_formatted_and_templates_do_not_add_claims(self):
        basis = {"rule": "margin_drop", "margin_prev": 3000, "margin_now": -500}
        for language in LANGUAGES:
            text = insight.template_text(basis, language)
            self.assertTrue(insight.text_is_grounded(text, basis))
        self.assertIn("₹3,000", insight.template_text(basis, "ta-IN"))
        self.assertIn("-₹500", insight.template_text(basis, "te-IN"))

    def test_language_registry_and_backend_string_keys_are_complete(self):
        self.assertEqual(set(LANGUAGES), {"ta-IN", "te-IN", "en-IN"})
        reference = set(STRINGS["ta-IN"])
        for code in LANGUAGES:
            self.assertEqual(set(STRINGS[code]), reference)
            self.assertTrue(all(isinstance(value, str) and value.strip() for value in STRINGS[code].values()))
            self.assertEqual(get_string(code, "consent"), STRINGS[code]["consent"])
            self.assertEqual(get_language(code).code, code)


if __name__ == "__main__":
    unittest.main()
