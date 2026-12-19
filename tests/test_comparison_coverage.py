import unittest
from datetime import date, timedelta

from app import compute, insight


def rows(kind, days, start, **values):
    first = date.fromisoformat(start)
    return [
        {"entry_type": kind, "entry_date": (first + timedelta(days=i)).isoformat(), **values}
        for i in range(days)
    ]


def sold(days, start, quantity=10, price=100):
    return rows("sold", days, start, item="tea", quantity=quantity, unit_price=price)


def spent(days, start, amount=100, item="rent", unit=None, quantity=None):
    return rows("spent", days, start, item=item, amount=amount, unit=unit, quantity=quantity)


class ComparisonCoverageTests(unittest.TestCase):
    def test_sales_and_rent_only_are_not_a_steady_comparison(self):
        result = compute.pick_action(sold(3, "2026-12-10"), spent(3, "2026-12-01"))
        self.assertEqual((result["rule"], result["reason"]), ("insufficient_data", "different_record_types"))

    def test_one_day_per_period_cannot_trigger_a_drop(self):
        now = sold(1, "2026-12-10") + spent(1, "2026-12-10", 400)
        before = sold(1, "2026-12-01") + spent(1, "2026-12-01", 100)
        result = compute.pick_action(now, before)
        self.assertEqual((result["rule"], result["reason"]), ("insufficient_data", "too_few_days"))

    def test_two_days_fail_and_three_days_can_compare(self):
        for days, expected in ((2, "insufficient_data"), (3, "margin_drop")):
            with self.subTest(days=days):
                now = sold(days, "2026-12-10") + spent(days, "2026-12-10", 400)
                before = sold(days, "2026-12-01") + spent(days, "2026-12-01", 100)
                self.assertEqual(compute.pick_action(now, before)["rule"], expected)

    def test_multiple_rows_on_one_day_count_once(self):
        now = sold(1, "2026-12-10") * 5 + spent(1, "2026-12-10", 400)
        before = sold(1, "2026-12-01") * 5 + spent(1, "2026-12-01", 100)
        self.assertEqual(compute.pick_action(now, before)["reason"], "too_few_days")

    def test_dues_need_three_current_days_but_no_previous_window(self):
        for days, expected in ((2, "insufficient_data"), (3, "dues_high")):
            with self.subTest(days=days):
                now = sold(days, "2026-12-10") + rows(
                    "owed_to_me", 1, "2026-12-10", person="Demo", amount=300 * days
                )
                self.assertEqual(compute.pick_action(now, [])["rule"], expected)

    def test_different_units_cannot_be_called_steady(self):
        now = sold(3, "2026-12-10") + spent(3, "2026-12-10", 100, "oil", "kg", 1)
        before = sold(3, "2026-12-01") + spent(3, "2026-12-01", 100, "oil", "litre", 1)
        result = compute.pick_action(now, before)
        self.assertEqual((result["rule"], result["reason"]), ("insufficient_data", "unit_mismatch"))

    def test_mixed_units_within_a_window_cannot_be_called_steady(self):
        now = (sold(3, "2026-12-10") + spent(3, "2026-12-10", 100, "oil", "kg", 1)
               + spent(1, "2026-12-10", 100, "oil", "litre", 1))
        before = sold(3, "2026-12-01") + spent(3, "2026-12-01", 100, "oil", "litre", 1)
        result = compute.pick_action(now, before)
        self.assertEqual((result["rule"], result["reason"]), ("insufficient_data", "unit_mismatch"))

    def test_invalid_or_missing_dates_do_not_count_as_recorded_days(self):
        now = sold(2, "2026-12-10") + [{"entry_type": "sold", "entry_date": "2026-02-30",
                                        "quantity": 10, "unit_price": 100}]
        result = compute.pick_action(now, sold(3, "2026-12-01"))
        self.assertEqual((result["rule"], result["reason"]), ("insufficient_data", "too_few_days"))

    def test_insufficient_templates_are_honest_and_grounded(self):
        for reason in ("too_few_days", "different_record_types", "unit_mismatch"):
            for variant in ("standard", "brief"):
                with self.subTest(reason=reason, variant=variant):
                    basis = {"rule": "insufficient_data", "reason": reason}
                    wording = insight.template_wording(basis, variant)
                    self.assertTrue(insight.wording_is_grounded(wording, basis))
                    self.assertNotIn("no major change", wording["text_en"].lower())
                    self.assertNotRegex(wording["text_en"], r"\d")

    def test_three_comparable_days_can_be_steady(self):
        now = sold(3, "2026-12-10") + spent(3, "2026-12-10", 100)
        before = sold(3, "2026-12-01") + spent(3, "2026-12-01", 100)
        self.assertEqual(compute.pick_action(now, before)["rule"], "none")


if __name__ == "__main__":
    unittest.main()
