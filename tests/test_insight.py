import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import insight, store
from data.seed_demo import seed_demo


class InsightTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_patch = patch.object(store, "DB_PATH", Path(temp.name) / "test.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        store.init_db()

    def test_saved_insight_has_one_text_and_selected_language(self):
        founder_id = seed_demo("2026-12-18")["founder_id"]
        result = insight.make_insight(founder_id, as_of="2026-12-18", language="te-IN")
        self.assertEqual(set(result), {"id", "rule", "text", "language", "basis"})
        self.assertEqual(result["rule"], "input_cost_rise")
        self.assertEqual(result["language"], "te-IN")
        self.assertEqual(result["text"], insight.template_text(result["basis"], "te-IN"))
        with closing(sqlite3.connect(store.DB_PATH)) as db:
            row = db.execute(
                "SELECT rule, basis_json, text, language FROM insights WHERE id = ?", (result["id"],)
            ).fetchone()
        self.assertEqual(row[0], "input_cost_rise")
        self.assertEqual(json.loads(row[1]), result["basis"])
        self.assertEqual(row[2:], (result["text"], "te-IN"))

    def test_templates_are_local_and_grounded_for_each_rule_and_language(self):
        cases = [
            {"rule": "input_cost_rise", "old_unit_cost": 10, "new_unit_cost": 12.5,
             "rise_pct": 25.0, "suggested_price_increase_per_unit": 2.5},
            {"rule": "dues_high", "dues": 300, "share_pct": 15.0},
            {"rule": "margin_drop", "margin_prev": 800, "margin_now": 600},
            {"rule": "none"},
            *[{"rule": "insufficient_data", "reason": reason} for reason in
              ("too_few_days", "different_record_types", "unit_mismatch")],
        ]
        for basis in cases:
            for language in ("ta-IN", "te-IN", "en-IN"):
                with self.subTest(rule=basis["rule"], language=language):
                    text = insight.template_text(basis, language)
                    self.assertTrue(text.strip())
                    self.assertLessEqual(len(text), 600)
                    self.assertTrue(insight.text_is_grounded(text, basis))

    def test_unsupported_language_fails_loudly(self):
        with self.assertRaisesRegex(ValueError, "ta-IN"):
            insight.template_text({"rule": "none"}, "fr-FR")

    def test_rounded_zero_per_unit_uses_the_total_calculated_cost(self):
        basis = {
            "rule": "input_cost_rise", "old_unit_cost": 10, "new_unit_cost": 10.1,
            "rise_pct": 1, "suggested_price_increase_per_unit": 0,
            "extra_cost_total": 2.5,
        }
        for code in ("ta-IN", "te-IN", "en-IN"):
            text = insight.template_text(basis, code)
            self.assertTrue(insight.text_is_grounded(text, basis))
            self.assertIn("2.5", text)


if __name__ == "__main__":
    unittest.main()
