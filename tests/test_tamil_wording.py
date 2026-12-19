import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import compute, insight
from window_helpers import window


class TamilWordingTests(unittest.TestCase):
    def setUp(self):
        self.cost = {
            "rule": "input_cost_rise", "item": "oil", "rise_pct": 25.0,
            "suggested_price_increase_per_unit": 3, "extra_cost_total": 300,
        }
        self.dues = {"rule": "dues_high", "dues": 150, "share_pct": 15.0}
        self.margin = {"rule": "margin_drop", "margin_prev": 3000, "margin_now": -500}

    def test_cost_uses_named_item_percentage_and_estimate(self):
        for variant in insight.WORDING_VARIANTS:
            wording = insight.template_wording(self.cost, variant)
            self.assertIn("எண்ணெய்", wording["text_ta"])
            self.assertIn("25%", wording["text_ta"])
            self.assertIn("சுமார் ₹3", wording["text_ta"])
            self.assertIn("per unit sold", wording["text_en"])
            self.assertTrue(insight.wording_is_grounded(wording, self.cost))
            self.assertTrue(insight.wording_matches_template(wording, self.cost))

    def test_known_items_are_in_tamil_and_unknown_names_are_preserved(self):
        for item, expected in insight._TAMIL_ITEMS.items():
            with self.subTest(item=item):
                wording = insight.template_wording({**self.cost, "item": item})
                self.assertIn(expected, wording["text_ta"])
                self.assertIsNone(re.search(r"[A-Za-z]", wording["text_ta"]))
        wording = insight.template_wording({**self.cost, "item": "special blend"})
        self.assertIn("‘special blend’", wording["text_ta"])

    def test_small_cost_increase_does_not_claim_zero_per_unit(self):
        basis = {**self.cost, "suggested_price_increase_per_unit": 0, "extra_cost_total": 2.5}
        for variant in insight.WORDING_VARIANTS:
            wording = insight.template_wording(basis, variant)
            self.assertIn("₹2.5", wording["text_ta"])
            self.assertNotIn("₹0", wording["text_ta"])
            self.assertIn("total extra cost", wording["text_en"])

    def test_per_unit_estimate_keeps_paise(self):
        sold = {"entry_type": "sold", "quantity": 100, "unit_price": 50}
        spent = {"entry_type": "spent", "item": "oil", "quantity": 10, "unit": "litre"}
        basis = compute.pick_action(window([sold, {**spent, "amount": 1250}]),
                                    window([sold, {**spent, "amount": 1000}], "2026-12-01"))
        self.assertEqual(basis["suggested_price_increase_per_unit"], 2.5)
        self.assertIn("₹2.5", insight.template_wording(basis)["text_ta"])

    def test_dues_and_negative_margin_keep_units_and_direction(self):
        for variant in insight.WORDING_VARIANTS:
            dues = insight.template_wording(self.dues, variant)
            self.assertIn("₹150", dues["text_ta"])
            self.assertIn("15%", dues["text_ta"])
            self.assertTrue(insight.wording_is_grounded(dues, self.dues))
            margin = insight.template_wording(self.margin, variant)
            self.assertIn("₹3,000", margin["text_ta"])
            self.assertIn("-₹500", margin["text_ta"])
            self.assertIn("from ₹3,000 to -₹500", margin["text_en"])
            self.assertTrue(insight.wording_is_grounded(margin, self.margin))

    def test_no_data_and_history_have_distinct_wording(self):
        reasons = ("too_few_days", "different_record_types", "unit_mismatch")
        for variant in insight.WORDING_VARIANTS:
            results = []
            for reason in reasons:
                basis = {"rule": "insufficient_data", "reason": reason}
                wording = insight.template_wording(basis, variant)
                results.append(wording["text_ta"])
                self.assertTrue(insight.wording_is_grounded(wording, basis))
            self.assertEqual(len(set(results)), len(reasons))

    def test_indian_grouping_and_decimal_rounding(self):
        for value, expected in [(0, "0"), (1234567.5, "12,34,567.5"),
                                (-12345.678, "-12,345.68"), (0.1 + 0.2, "0.3")]:
            self.assertEqual(insight._format_number(value), expected)

    def test_factual_errors_cannot_pass_as_approved_wording(self):
        examples = [
            (self.margin, {"text_ta": "நாளை 500 பொருட்கள் விற்றால் ₹3,000 கிடைக்கும்.",
                           "text_en": "If you sell 500 tomorrow, you will get ₹3,000."}),
            (self.dues, {"text_ta": "நிலுவை 150 உள்ளது.", "text_en": "Dues are 150."}),
            ({"rule": "insufficient_data", "reason": "too_few_days"},
             {"text_ta": "இன்றைய வருவாய் ₹500.", "text_en": "Today's revenue is ₹500."}),
            (self.cost, {**insight.template_wording(self.cost),
                         "text_ta": insight.template_wording(self.cost)["text_ta"] + " நாளை லாபம் உயரும்."}),
        ]
        for basis, wording in examples:
            with self.subTest(rule=basis["rule"]):
                self.assertFalse(insight.wording_matches_template(wording, basis))

    def test_choice_parsing_is_strict(self):
        for variant in insight.WORDING_VARIANTS:
            result = insight.parse_wording_choice(json.dumps({"variant": variant}), self.dues)
            self.assertEqual(result, insight.template_wording(self.dues, variant))
        for invalid in ('{}', '{"variant":"other"}', '{"variant":"brief","extra":1}',
                        '{"variant":null}', 'not JSON', '[]'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                insight.parse_wording_choice(invalid, self.dues)

    def test_request_limits_both_models_and_rejects_unknown_model(self):
        for model in insight.WORDING_MODELS:
            request = insight.wording_request(self.cost, model)
            self.assertEqual(request["model"], model)
            self.assertEqual(request["max_tokens"], 80)
            self.assertEqual(request["request_options"]["max_retries"], 0)
            choices = json.loads(request["messages"][1]["content"])
            self.assertEqual(set(choices), set(insight.WORDING_VARIANTS))
            self.assertTrue(all(choices[v] == insight.template_wording(self.cost, v)["text_ta"]
                                for v in choices))
        with self.assertRaises(ValueError):
            insight.wording_request(self.cost, "unknown")

    def test_model_adapter_selects_each_model_without_changing_facts(self):
        response = SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content='{"variant":"brief"}')
        )])
        with patch.dict("os.environ", {"SARVAM_API_KEY": "test-only"}), patch("sarvamai.SarvamAI") as sdk:
            sdk.return_value.chat.completions_v2.return_value = response
            for model in insight.WORDING_MODELS:
                result = insight.write_with_sarvam(self.dues, model=model)
                self.assertEqual(result, insight.template_wording(self.dues, "brief"))
                self.assertEqual(sdk.return_value.chat.completions_v2.call_args.kwargs["model"], model)

    def test_calculated_cases_all_render_grounded_wording(self):
        sold = lambda q, p: {"entry_type": "sold", "quantity": q, "unit_price": p}
        spent = lambda amount: {"entry_type": "spent", "amount": amount}
        owed = lambda amount: {"entry_type": "owed_to_me", "amount": amount}
        cases = [([sold(10, 100), owed(150)], [], "dues_high"),
                 ([sold(10, 100), spent(600)], [sold(10, 100), spent(200)], "margin_drop"),
                 ([sold(10, None)], [sold(10, 100)], "insufficient_data"),
                 ([], [], "insufficient_data")]
        for current, previous, expected in cases:
            basis = compute.pick_action(window(current), window(previous, "2026-12-01"))
            self.assertEqual(basis["rule"], expected)
            for variant in insight.WORDING_VARIANTS:
                self.assertTrue(insight.wording_is_grounded(insight.template_wording(basis, variant), basis))


if __name__ == "__main__":
    unittest.main()
