import unittest

from app import compute
from window_helpers import window


def entry(kind, **fields):
    return {"entry_type": kind, **fields}


class ComputeTests(unittest.TestCase):
    def test_guide_oil_example(self):
        previous = [
            entry("sold", item="meals", quantity=100, unit_price=60),
            entry("spent", item="oil", quantity=10, unit="litre", amount=1200),
            entry("spent", item="rice", quantity=40, unit="kg", amount=2000),
        ]
        current = [
            entry("sold", item="meals", quantity=100, unit_price=60),
            entry("spent", item="oil", quantity=10, unit="litre", amount=1500),
            entry("spent", item="rice", quantity=40, unit="kg", amount=2000),
            entry("owed_to_me", person="Customer", amount=300),
        ]
        action = compute.pick_action(window(current), window(previous, "2026-12-01"))
        self.assertEqual(action["rule"], "input_cost_rise")
        self.assertEqual(action["item"], "oil")
        self.assertEqual(action["rise_pct"], 25.0)
        self.assertEqual(action["suggested_price_increase_per_unit"], 3)
        self.assertEqual(action["totals_now"]["margin"], 7500)

    def test_high_dues(self):
        current = [entry("sold", quantity=10, unit_price=100), entry("owed_to_me", amount=150)]
        action = compute.pick_action(window(current), [])
        self.assertEqual(action["rule"], "dues_high")
        self.assertEqual(action["share_pct"], 15)

    def test_dues_paid_reduces_outstanding_by_person(self):
        totals = compute.window_totals([
            entry("owed_to_me", person="Ravi", amount=500),
            entry("dues_paid", person="Ravi", amount=200),
            entry("owed_to_me", person="Mala", amount=100),
            entry("dues_paid", person="Someone else", amount=100),
        ])
        self.assertEqual(totals["dues"], 400)

    def test_margin_drop(self):
        previous = [entry("sold", quantity=10, unit_price=100), entry("spent", amount=200)]
        current = [entry("sold", quantity=10, unit_price=100), entry("spent", amount=400)]
        self.assertEqual(compute.pick_action(window(current), window(previous, "2026-12-01"))["rule"], "margin_drop")

    def test_no_significant_change(self):
        previous = [entry("sold", quantity=10, unit_price=100), entry("spent", amount=0)]
        current = [entry("sold", quantity=10, unit_price=100), entry("spent", amount=150)]
        self.assertEqual(compute.pick_action(window(current), window(previous, "2026-12-01"))["rule"], "none")

    def test_incomplete_values_do_not_trigger_trends(self):
        previous = [entry("sold", quantity=10, unit_price=100)]
        current = [entry("sold", quantity=10, unit_price=None), entry("spent", amount=None)]
        totals = compute.window_totals(current)
        self.assertEqual(totals["incomplete"], 2)
        action = compute.pick_action(window(current), window(previous, "2026-12-01"))
        self.assertEqual(action["rule"], "insufficient_data")
        self.assertEqual(action["reason"], "different_record_types")

    def test_different_units_are_not_compared(self):
        previous = [entry("sold", quantity=10, unit_price=100),
                    entry("spent", item="oil", quantity=1, unit="litre", amount=100)]
        current = [entry("sold", quantity=10, unit_price=100),
                   entry("spent", item="oil", quantity=0.5, unit="kg", amount=100)]
        action = compute.pick_action(window(current), window(previous, "2026-12-01"))
        self.assertEqual((action["rule"], action["reason"]), ("insufficient_data", "unit_mismatch"))

    def test_unit_cost_aggregation_and_missing_units(self):
        rows = [
            entry("spent", item="Oil", quantity=2, unit="Litre", amount=200),
            entry("spent", item="oil", quantity=3, unit="litre", amount=450),
            entry("spent", item="rice", quantity=2, unit=None, amount=100),
            entry("spent", item="salt", quantity=0, unit="kg", amount=10),
        ]
        self.assertEqual(compute.unit_costs(rows), {"oil": (5, 650, 130)})

    def test_empty_window(self):
        action = compute.pick_action([], [entry("sold", quantity=10, unit_price=100)])
        self.assertEqual(action["rule"], "insufficient_data")
        self.assertEqual(action["reason"], "too_few_days")

    def test_invalid_number_is_reported(self):
        with self.assertRaises(ValueError):
            compute.window_totals([entry("sold", quantity=1, unit_price=float("nan"))])


if __name__ == "__main__":
    unittest.main()
