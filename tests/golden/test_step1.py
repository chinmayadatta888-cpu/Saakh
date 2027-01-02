from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import chain, store, verifier
from scripts import run_bakeoff
from scripts.run_golden_suite import (ADVICE_PATH, MAX_FALLBACK_SHARE, MAX_QUESTION_SHARE, Player, evaluate_templates, load_scenarios, percentile,
                                      question_share, run_advice, run_ideas, run_live)
from test_agent import answer
from test_support import fake_clients
from tests.golden import oracle
from tests.golden.seed_histories import AS_OF, build_seed_histories, canonical_seed_bytes


class LiveSystemTests(unittest.TestCase):
    def test_live_suite_measures_first_audio_with_fake_services(self):
        with tempfile.TemporaryDirectory() as directory:
            report = run_live(output_dir=directory, clients={
                **fake_clients(), "agent": lambda _payload: answer("Well done. Note the cost tonight.")})
        self.assertEqual(report["hard_gate_pass_count"], report["scenario_count"])
        self.assertEqual(report["model_calls"], {1: report["scenario_count"]})
        self.assertIsNotNone(report["first_audio_p90_ms"])

    def test_few_replies_end_in_a_question_in_both_suites(self):
        """Repeats the last recorded live run of each suite through today's code. Record again with --record."""
        rows = []
        for name, run in (("live", run_live), ("ideas", run_ideas)):
            with tempfile.TemporaryDirectory() as directory, self.subTest(suite=name):
                report = run(output_dir=directory, player=Player(name, fake_clients()["tts"]))
                rows += report["results"]
                print(f"{name}: {report['question_share']:.1%} of {report['scenario_count']} replies end in a question")
                self.assertLessEqual(report["question_share"], MAX_QUESTION_SHARE)
                self.assertEqual(report["over_three_sentences"], 0)
        print(f"Both suites: {question_share(rows):.1%} of {len(rows)}")
        self.assertLessEqual(question_share(rows), MAX_QUESTION_SHARE)

    def test_the_recorded_advice_run_still_passes(self):
        """15 advice questions: no fallback, nothing repeated, every recommendation calculated or from the owner."""
        with tempfile.TemporaryDirectory() as directory:
            report = run_advice(output_dir=directory, player=Player("advice", fake_clients()["tts"]))
        rows = report["results"]
        self.assertEqual(len(rows), 15)
        self.assertEqual({row["language"] for row in rows}, {"en-IN", "te-IN", "ta-IN"})
        businesses = {row["business"] for row in json.loads(ADVICE_PATH.read_text(encoding="utf-8"))}
        self.assertGreaterEqual(len(businesses), 6)
        self.assertEqual([(row["scenario_id"], row["hard_gates"]) for row in rows if not row["hard_gate_pass"]], [])
        self.assertLessEqual(report["fallback_share"], MAX_FALLBACK_SHARE)

    def test_a_reply_that_asks_something_counts_as_a_question(self):
        with tempfile.TemporaryDirectory() as directory:
            report = run_live(output_dir=directory, clients={
                **fake_clients(), "agent": lambda _payload: answer("Nearly there. How much was the gas bill?")})
        self.assertEqual(report["question_share"], 1)

    def test_percentile_is_a_measured_value(self):
        self.assertEqual(percentile(range(1, 20), 0.9), 18)
        self.assertEqual(percentile([7], 0.9), 7)


class SeedHistoryTests(unittest.TestCase):
    def test_same_seed_has_byte_identical_canonical_data_and_valid_chains(self):
        with tempfile.TemporaryDirectory() as directory:
            first = build_seed_histories(Path(directory) / "first")
            second = build_seed_histories(Path(directory) / "second")
            for founder in ("A", "B"):
                self.assertEqual(canonical_seed_bytes(first[founder]), canonical_seed_bytes(second[founder]))
                db = sqlite3.connect(first[founder])
                db.row_factory = sqlite3.Row
                rows = [dict(row) for row in db.execute("SELECT * FROM entries ORDER BY id")]
                self.assertTrue(rows)
                self.assertEqual({row["source"] for row in rows}, {"seed_demo"})
                self.assertTrue(chain.verify_chain(rows))
                self.assertEqual(min(row["entry_date"] for row in rows), "2026-12-01")
                self.assertEqual(max(row["entry_date"] for row in rows), AS_OF)
                self.assertGreaterEqual(len({row["entry_date"] for row in rows}), 20)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM golden_supplier_bills").fetchone()[0], 3)
                db.close()

    def test_seed_builder_refuses_to_overwrite_an_existing_run(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "founder_a.db"
            path.write_bytes(b"keep this existing file")
            with self.assertRaises(FileExistsError):
                build_seed_histories(directory)
            self.assertEqual(path.read_bytes(), b"keep this existing file")

    def test_synthetic_seed_has_missing_gas_cost_late_dues_and_weekly_sales(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = build_seed_histories(directory)
            db = sqlite3.connect(paths["A"])
            db.row_factory = sqlite3.Row
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM entries WHERE entry_type='spent' AND lower(item)='gas'"
            ).fetchone()[0], 0)
            self.assertGreater(db.execute(
                "SELECT COUNT(*) FROM entries WHERE entry_type='owed_to_me'"
            ).fetchone()[0], 0)
            self.assertGreater(db.execute("SELECT COUNT(*) FROM open_threads").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM golden_entities WHERE entity_type='supplier'").fetchone()[0], 4)
            db.close()


class VerifierTests(unittest.TestCase):
    def test_latin_numbers_currency_percent_and_rounding(self):
        found = verifier.extract_numbers("The recorded amount is ₹1,040 and the share is 12.5%.")
        self.assertEqual(found.values, (verifier.Decimal("1040"), verifier.Decimal("12.5")))
        self.assertTrue(verifier.check_numbers("₹1,040 and 12.50%", [1040, 12.5]).passed)
        self.assertTrue(verifier.check_numbers("₹1,040.01", [1040.01]).passed)

    def test_amount_shift_is_rejected(self):
        self.assertFalse(verifier.check_numbers("The bill is ₹1,400.", [1040]).passed)
        self.assertTrue(verifier.check_numbers("The bill is ₹1,040.", [1040]).passed)

    def test_tamil_telugu_digits_and_number_words_are_violations(self):
        for value in ("₹௧௦௦", "₹౧౦౦", "ஐந்து ரூபாய்", "ఐదు రూపాయలు"):
            with self.subTest(value=value):
                result = verifier.extract_numbers(value)
                self.assertTrue(result.violations)

    def test_entities_must_exist_in_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = build_seed_histories(directory)["A"]
            self.assertTrue(verifier.check_entities(["Anand Rice Traders"], path).passed)
            result = verifier.check_entities(["Invented Supplier"], path)
            self.assertFalse(result.passed)
            self.assertIn("unknown_entity:Invented Supplier", result.violations)

    def test_false_absence_is_flagged_and_allowed_missing_claim_is_narrow(self):
        self.assertFalse(verifier.check_false_absence("No record exists.", [], True).passed)
        self.assertTrue(verifier.check_false_absence("No record of gas cost.", ["gas"], True).passed)
        self.assertFalse(verifier.check_false_absence("பதிவு இல்லை", [], True).passed)
        self.assertFalse(verifier.check_false_absence("నమోదు లేదు", [], True).passed)
        self.assertTrue(verifier.check_false_absence("நிகழ்வுகள் எதுவும் இல்லை", [], False).passed)

    def test_polarity_checks_up_and_down_in_three_languages(self):
        self.assertFalse(verifier.check_polarity("Sales rose.", {"change": -10}).passed)
        self.assertFalse(verifier.check_polarity("விற்பனை உயர்ந்தது.", {"change": -10}).passed)
        self.assertFalse(verifier.check_polarity("ఖర్చు తగ్గింది.", {"change": 10}).passed)
        self.assertTrue(verifier.check_polarity("Sales fell.", {"change": -10}).passed)

    def test_polarity_signals_allow_sales_down_and_costs_up_in_one_reply(self):
        facts = {"polarity_signals": [
            {"terms": ["sales"], "change": -10},
            {"terms": ["costs"], "change": 10},
        ]}
        self.assertTrue(verifier.check_polarity("Sales fell, while costs rose.", facts).passed)
        self.assertFalse(verifier.check_polarity("Sales rose, while costs rose.", facts).passed)


class GoldenSuiteTests(unittest.TestCase):
    def test_scenarios_have_required_language_counts_categories_and_oracles(self):
        scenarios = load_scenarios()
        self.assertEqual(len(scenarios), 19)
        self.assertEqual(sum(row["language"] == "en-IN" for row in scenarios), 10)
        self.assertEqual(sum(row["language"] == "ta-IN" for row in scenarios), 6)
        self.assertEqual(sum(row["language"] == "te-IN" for row in scenarios), 3)
        self.assertEqual(len({row["id"] for row in scenarios}), 19)
        required = {"hidden_margin_leak", "credit_order_pushback_trap", "honest_partial_data",
                    "cross_history_pattern", "action_draft"}
        self.assertTrue(required.issubset({row["category"] for row in scenarios}))
        for row in scenarios:
            self.assertIn(row["oracle"], oracle.ORACLES)
            self.assertIsInstance(row["must_cite"], list)
            self.assertIsInstance(row["allowed_missing_claims"], list)
            self.assertNotIn("expected_numbers", row)
            self.assertIn(row["language"], {"en-IN", "ta-IN", "te-IN"})
            if row["language"] == "ta-IN":
                self.assertRegex(row["user_utterance"], r"[\u0B80-\u0BFF]")
            elif row["language"] == "te-IN":
                self.assertRegex(row["user_utterance"], r"[\u0C00-\u0C7F]")

    def test_oracles_compute_missing_cost_and_credit_cash_gap(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = build_seed_histories(directory)
            scenarios = load_scenarios()
            partial = next(row for row in scenarios if row["id"] == "en_a_missing_chutney_cost")
            credit = next(row for row in scenarios if row["id"] == "en_a_credit_order_trap")
            partial_result = oracle.run_oracle(partial["oracle"], paths["A"], 1, partial)
            credit_result = oracle.run_oracle(credit["oracle"], paths["A"], 1, credit)
            self.assertFalse(partial_result["tool_outputs"]["purchase_cost_known"])
            self.assertEqual(credit_result["tool_outputs"]["cash_gap_days"], 23)
            self.assertEqual(credit_result["tool_outputs"]["supplier_payment_cadence_days"], 7)

    def test_template_harness_smoke_is_offline_and_returns_hard_gates(self):
        with tempfile.TemporaryDirectory() as directory:
            path = build_seed_histories(directory)["A"]
            scenario = next(row for row in load_scenarios() if row["id"] == "en_a_cross_history")
            with patch.object(store, "DB_PATH", path):
                result = evaluate_templates(scenario, path)
            self.assertEqual(result["scenario_id"], scenario["id"])
            self.assertEqual(set(result["hard_gates"]), {"numbers", "entities", "false_absence", "polarity"})
            self.assertIsInstance(result["latency_ms"], int)
            self.assertTrue(result["reply"])

    def test_bakeoff_harness_accepts_a_fake_client_without_network(self):
        class FakeClient:
            def tool_request(self, prompt, tools, *, max_tokens):
                if "3 days late" in prompt or "3 நாட்கள்" in prompt:
                    calls = [
                        {"name": "get_weekly_totals", "arguments": {"window": "latest_7_days"}},
                        {"name": "get_overdue_dues", "arguments": {"days_overdue_at_least": 3}},
                    ]
                elif "rice purchase" in prompt or "அரிசி வாங்கிய" in prompt:
                    calls = [{"name": "get_item_unit_cost", "arguments": {"item": "Rice", "unit": "kg"}}]
                else:
                    calls = [{"name": "get_weekly_totals", "arguments": {"window": "latest_7_days"}}]
                return {"tool_calls": calls, "text": "", "usage": {"input_tokens": 50, "output_tokens": 20},
                        "latency_ms": 4}

            def packet_request(self, prompt, *, max_tokens):
                if '"language":"ta-IN"' in prompt:
                    reply = "நான் ஒரு கேள்வி கேட்கிறேன்."
                elif '"language":"te-IN"' in prompt:
                    reply = "దయచేసి చెప్పండి."
                else:
                    reply = "I can ask a question."
                packet = {"cited_facts": [], "allowed_missing_claims": [],
                          "decision_stance": "ask", "spoken_reply": reply}
                return {"text": json.dumps(packet, ensure_ascii=False),
                        "usage": {"input_tokens": 70, "output_tokens": 30}, "latency_ms": 6}

        base = run_bakeoff.load_config()
        # The fake client costs nothing, so the real rates' expiry dates do not matter here.
        config = {**base, "verify_before_live": False, "budget_guard_inr": 18,
                  "models": [{**model, "rates_valid_through": None} for model in base["models"]]}
        with tempfile.TemporaryDirectory() as directory, patch.object(run_bakeoff, "PROJECT", Path(directory)):
            result = run_bakeoff.run_bakeoff(
                run_id="fake_bakeoff", rates_verified=True, config=config,
                client_factory=lambda _model: FakeClient(),
            )
            self.assertTrue(Path(result["jsonl_path"]).exists())
        self.assertEqual(len(result["model_results"]), 4)
        self.assertTrue(all(model["tool_summary"] == {"valid": 6, "total": 6}
                            for model in result["model_results"]))
        self.assertTrue(all(model["packet_summary"]["json_valid"] == 8
                            for model in result["model_results"]))
        self.assertLessEqual(result["budget_reserved_inr"], 18)

    def test_native_language_gate_allows_only_script_digits_and_known_entity_names(self):
        self.assertTrue(run_bakeoff._script_check("அரிசி Anand Rice Traders 25", "ta-IN",
                                                  ["Anand Rice Traders"]))
        self.assertFalse(run_bakeoff._script_check("அரிசி sales 25", "ta-IN"))
        self.assertTrue(run_bakeoff._script_check("అమ్మకాలు 30", "te-IN"))

    def test_bakeoff_input_reserve_is_utf8_byte_upper_bound(self):
        self.assertEqual(run_bakeoff._token_estimate("தமிழ்", 220),
                         (len("தமிழ்".encode("utf-8")), 220))

    def test_confirmed_gemini_free_tier_reports_zero_but_keeps_paid_budget_reserve(self):
        config = run_bakeoff.load_config()
        model = next(item for item in config["models"] if item["provider"] == "gemini")
        paid_upper_bound = run_bakeoff._model_cost(config, model, 1000, 1000)
        config["gemini_account_tier"] = "free"
        self.assertEqual(run_bakeoff._reported_model_cost(config, model, 1000, 1000), 0)
        self.assertGreater(paid_upper_bound, 0)

    def test_gemini_interactions_parser_reads_function_calls_and_output_text(self):
        response = {"steps": [
            {"type": "function_call", "name": "get_weekly_totals",
             "arguments": '{"window":"latest_7_days"}'},
            {"type": "model_output", "content": [{"type": "text", "text": "₹1,240"}]},
        ], "usage": {"input_tokens": 30, "output_tokens": 4}}
        calls, output = run_bakeoff._extract_calls_and_text(response, "gemini")
        self.assertEqual(calls, [{"name": "get_weekly_totals", "arguments": {"window": "latest_7_days"}}])
        self.assertEqual(output, "₹1,240")
        self.assertEqual(run_bakeoff._extract_usage(response, "gemini"),
                         {"input_tokens": 30, "output_tokens": 4})


if __name__ == "__main__":
    unittest.main()
