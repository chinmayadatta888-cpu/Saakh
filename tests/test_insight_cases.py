import unittest

from app import compute, insight
from window_helpers import window


def sold(quantity=100, price=100):
    return {"entry_type": "sold", "quantity": quantity, "unit_price": price}


def spent(amount, quantity=1, unit="litre"):
    return {"entry_type": "spent", "item": "oil", "quantity": quantity, "unit": unit, "amount": amount}


def dues(amount):
    return {"entry_type": "owed_to_me", "amount": amount}


class SyntheticInsightCases(unittest.TestCase):
    def test_twelve_business_cases(self):
        cases = [
            ("oil rise", [sold(), spent(150)], [sold(), spent(100)], "input_cost_rise"),
            ("rise threshold", [sold(), spent(110)], [sold(), spent(100)], "input_cost_rise"),
            ("small rise", [sold(), spent(109)], [sold(), spent(100)], "none"),
            ("dues threshold", [sold(100, 10), dues(150)], [], "dues_high"),
            ("low dues", [sold(100, 10), dues(140)], [], "insufficient_data"),
            ("margin drop", [sold(10, 100), spent(300, unit=None)],
             [sold(10, 100), spent(100, unit=None)], "margin_drop"),
            ("margin threshold", [sold(10, 100), spent(150, unit=None)],
             [sold(10, 100), spent(0, unit=None)], "none"),
            ("empty current", [], [sold()], "insufficient_data"),
            ("no history", [sold()], [], "insufficient_data"),
            ("missing price", [sold(price=None)], [sold()], "insufficient_data"),
            ("different units", [sold(), spent(100, unit="kg")],
             [sold(), spent(100, unit="litre")], "insufficient_data"),
            ("rule priority", [sold(10, 100), spent(150), dues(200)],
             [sold(10, 100), spent(100)], "input_cost_rise"),
        ]
        for name, current, previous, expected in cases:
            with self.subTest(case=name):
                basis = compute.pick_action(window(current), window(previous, "2026-12-01"))
                self.assertEqual(basis["rule"], expected)
                for language in ("ta-IN", "te-IN", "en-IN"):
                    text = insight.template_text(basis, language)
                    self.assertTrue(insight.text_is_grounded(text, basis))


if __name__ == "__main__":
    unittest.main()
