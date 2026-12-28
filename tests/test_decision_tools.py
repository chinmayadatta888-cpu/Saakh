import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from app import decision_tools, store


class DecisionToolTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "tools.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("tool-founder", "Synthetic shop", is_demo=True)

    def test_product_margin_uses_only_latest_stored_cost_and_exact_math(self):
        store.record_product_cost(self.founder_id, "Tea", "cup", 18.25)
        result = decision_tools.compute_product_margin(self.founder_id, "tea", 30, "cup")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["unit_cost"], 18.25)
        self.assertEqual(result["margin_per_unit"], 11.75)
        self.assertEqual(result["margin_pct"], 39.17)
        missing = decision_tools.compute_product_margin(self.founder_id, "coffee", 30, "cup")
        self.assertEqual(missing["reason"], "unit_cost_missing")
        mismatch = decision_tools.compute_product_margin(self.founder_id, "tea", 30, "plate")
        self.assertEqual(mismatch["reason"], "unit_mismatch")

    def test_credit_order_cash_gap_uses_cash_due_commitments_and_exact_math(self):
        store.record_cash_position(self.founder_id, 500)
        store.add_business_commitment(self.founder_id, "expected_cash_in", 1000, due_on="2026-12-03", party="Customer")
        store.add_business_commitment(self.founder_id, "supplier_due", 4000, due_on="2026-12-05", party="Supplier")
        store.add_business_commitment(self.founder_id, "expected_cash_out", 300, due_on="2026-12-06")
        result = decision_tools.simulate_decision(
            self.founder_id, order_cost=3000, customer_payment_amount=10000,
            customer_payment_days=10, supplier_due_days=3, today=date(2026, 12, 1),
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["known_expected_in_before_payment"], 1000)
        self.assertEqual(result["known_committed_out_before_payment"], 4300)
        self.assertEqual(result["open_supplier_dues"], 4000)
        self.assertEqual(result["cash_gap"], 5800)
        self.assertEqual(result["projected_cash_after_customer_payment"], 4200)

    def test_cash_gap_refuses_to_guess_missing_current_cash(self):
        result = decision_tools.simulate_decision(
            self.founder_id, order_cost=100, customer_payment_amount=500,
            customer_payment_days=5, supplier_due_days=1, today=date(2026, 12, 1),
        )
        self.assertEqual(result, {"status": "insufficient_data", "reason": "cash_position_missing"})

    def test_advance_message_is_structured_localized_and_uses_given_amount(self):
        result = decision_tools.draft_message(
            recipient="Supplier", advance_amount=5800, language="en-IN",
        )
        self.assertEqual(result["channel"], "WhatsApp")
        self.assertTrue(result["is_draft"])
        self.assertEqual(result["advance_amount"], 5800)
        self.assertIn("₹5,800", result["message"])
        tamil = decision_tools.draft_message(recipient="விற்பனையாளர்", advance_amount=1250.50, language="ta-IN")
        self.assertIn("₹1,250.50", tamil["message"])
        self.assertRegex(tamil["message"], r"[\u0B80-\u0BFF]")


if __name__ == "__main__":
    unittest.main()
