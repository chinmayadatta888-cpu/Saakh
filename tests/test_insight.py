import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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

    def test_seed_is_synthetic_and_repeatable(self):
        first = seed_demo("2026-12-18")
        second = seed_demo("2026-12-18")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["founder_id"], second["founder_id"])
        rows = store.list_entries(first["founder_id"])
        self.assertEqual(len({row["entry_date"] for row in rows}), 28)
        self.assertTrue(all(row["source"] == "seed_demo" for row in rows))
        with closing(sqlite3.connect(store.DB_PATH)) as db:
            self.assertEqual(db.execute("SELECT is_demo FROM founders").fetchone()[0], 1)

    def test_local_insight_is_saved_and_uses_correct_windows(self):
        founder = seed_demo("2026-12-18")["founder_id"]
        with patch.object(insight, "write_with_sarvam", side_effect=AssertionError("live call")):
            result = insight.make_insight(founder, as_of="2026-12-18")
        self.assertEqual(result["rule"], "input_cost_rise")
        self.assertEqual(result["basis"]["rise_pct"], 25)
        self.assertEqual(result["basis"]["suggested_price_increase_per_unit"], 3)
        self.assertEqual(result["wording_source"], "template")
        with closing(sqlite3.connect(store.DB_PATH)) as db:
            row = db.execute(
                "SELECT rule, basis_json, text_ta, text_en FROM insights WHERE id = ?", (result["id"],)
            ).fetchone()
        self.assertEqual(row[0], "input_cost_rise")
        self.assertEqual(json.loads(row[1]), result["basis"])
        self.assertEqual(row[2:], (result["text_ta"], result["text_en"]))

    def test_grounding_rejects_invented_numbers_and_number_words(self):
        basis = {"rule": "dues_high", "dues": 300, "share_pct": 15}
        good = {"text_ta": "நிலுவை ₹300 உள்ளது.", "text_en": "Dues are ₹300, or 15% of sales."}
        self.assertTrue(insight.wording_is_grounded(good, basis))
        self.assertFalse(insight.wording_is_grounded({**good, "text_en": "Dues are ₹999."}, basis))
        self.assertFalse(insight.wording_is_grounded({**good, "text_en": "Dues are fifteen percent."}, basis))
        self.assertTrue(insight.wording_is_grounded({**good, "text_ta": "நிலுவை ₹௩௦௦ உள்ளது."}, basis))

    def test_model_failure_or_unsupported_numbers_use_template(self):
        founder = seed_demo("2026-12-18")["founder_id"]
        bad_writer = Mock(return_value={"text_ta": "விலை 999.", "text_en": "The cost rose by 999%."})
        result = insight.make_insight(founder, as_of="2026-12-18", writer=bad_writer)
        self.assertEqual(result["wording_source"], "template")
        failed_writer = Mock(side_effect=RuntimeError("unavailable"))
        result = insight.make_insight(founder, as_of="2026-12-18", writer=failed_writer)
        self.assertEqual(result["wording_source"], "template")

    def test_only_approved_wording_is_used(self):
        founder = seed_demo("2026-12-18")["founder_id"]
        wording = {"text_ta": "எண்ணெய் விலை 25% உயர்ந்தது.",
                   "text_en": "Oil cost rose by 25%. Review the selling price."}
        result = insight.make_insight(founder, as_of="2026-12-18", writer=Mock(return_value=wording))
        self.assertEqual(result["wording_source"], "template")
        basis = result["basis"]
        wording = insight.template_wording(basis, "brief")
        result = insight.make_insight(founder, as_of="2026-12-18", writer=Mock(return_value=wording))
        self.assertEqual(result["wording_source"], "model")
        self.assertEqual(result["text_ta"], wording["text_ta"])

    def test_insufficient_history_is_reported(self):
        founder = store.get_or_create_founder("demo-empty", "Empty demo", is_demo=True)
        result = insight.make_insight(founder, as_of="2026-12-18")
        self.assertEqual(result["rule"], "insufficient_data")
        self.assertEqual(result["basis"]["reason"], "too_few_days")
        facts = {"sold": [{"item": "tea", "quantity": 2, "unit_price": 10}],
                 "spent": [], "owed_to_me": []}
        turn = store.save_turn(founder, "browser", "Synthetic", "codemix", facts)
        store.save_entries(founder, turn, facts, "2026-12-18", source="seed_demo")
        result = insight.make_insight(founder, as_of="2026-12-18")
        self.assertEqual(result["basis"]["reason"], "too_few_days")

    def test_templates_cover_each_rule(self):
        cases = [
            {"rule": "input_cost_rise", "item": "oil", "rise_pct": 25.0,
             "suggested_price_increase_per_unit": 3},
            {"rule": "dues_high", "dues": 300, "share_pct": 15.0},
            {"rule": "margin_drop", "margin_prev": 800, "margin_now": 600},
            {"rule": "none"},
        ]
        for basis in cases:
            with self.subTest(rule=basis["rule"]):
                wording = insight.template_wording(basis)
                self.assertTrue(insight.wording_is_grounded(wording, basis))

    def test_sarvam_adapter_with_mock_client(self):
        response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content='{"variant":"brief"}'
        ))])
        with patch.dict(os.environ, {"SARVAM_API_KEY": "test-only"}), patch("sarvamai.SarvamAI") as sdk:
            sdk.return_value.chat.completions_v2.return_value = response
            wording = insight.write_with_sarvam({"rule": "none"})
            self.assertEqual(wording, insight.template_wording({"rule": "none"}, "brief"))
            options = sdk.return_value.chat.completions_v2.call_args.kwargs
            self.assertEqual(options["response_format"]["type"], "json_schema")
            self.assertEqual(options["max_tokens"], 80)
            self.assertEqual(options["request_options"]["max_retries"], 0)
            self.assertEqual(options["response_format"]["json_schema"]["schema"]["properties"]["variant"]["enum"],
                             ["standard", "brief"])


if __name__ == "__main__":
    unittest.main()
