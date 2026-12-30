import json
import tempfile
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import chain, compute, mentor, store
from app.store import INDIA_TIME
from test_support import FACTS, fake_clients


EMPTY_FACTS = {"sold": [], "spent": [], "owed_to_me": [], "dues_paid": []}


class MentorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "mentor.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("mentor-founder", "Synthetic", is_demo=True)
        self.founder = store.get_founder(self.founder_id)
        self.language = "en-IN"

    def open_session(self, clients=None, language=None):
        return mentor.converse(self.founder, text="", language=language or self.language,
                               clients=clients or fake_clients(facts=EMPTY_FACTS))

    def answer(self, session_id, text, clients, language=None):
        return mentor.converse(self.founder, session_id=session_id, text=text,
                               language=language or self.language, clients=clients)

    def confirm_facts(self, facts, language=None):
        clients = fake_clients(facts=facts)
        opened = self.open_session(clients, language)
        pending = self.answer(opened["session_id"], "Today was busy", clients, language)
        self.assertEqual(pending["stage"], "CONFIRM")
        saved = self.answer(opened["session_id"], "Yes", clients, language)
        return opened, pending, saved, clients

    def test_open_greeting_identifies_ai_and_no_data_is_not_saved(self):
        clients = fake_clients(facts=EMPTY_FACTS)
        opening = self.open_session(clients)
        self.assertEqual(opening["stage"], "OPEN")
        self.assertIn("AI business partner", opening["reply_text"])
        response = self.answer(opening["session_id"], "unclear", clients)
        self.assertEqual(response["stage"], "LISTEN")
        self.assertEqual(store.list_entries(self.founder_id), [])
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)

    def test_ai_introduced_is_persisted_and_not_repeated_on_turn_two(self):
        clients = fake_clients(facts=EMPTY_FACTS)
        clients["planner"] = SimpleNamespace(complete=Mock(return_value=SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                content=json.dumps({"spoken_reply": "I am Saakh, an AI assistant. How is business?"}),
                tool_calls=[],
            ))]
        )))
        opened = self.open_session(clients)
        stored = store.get_conversation_session(opened["session_id"], self.founder_id)
        self.assertTrue(stored["state"]["ai_introduced"])
        second = self.answer(opened["session_id"], "Hi, how are you doing?", clients)
        self.assertNotIn("AI assistant", second["reply_text"])
        self.assertIn("How is business?", second["reply_text"])
        self.assertTrue(store.get_conversation_session(opened["session_id"], self.founder_id)["state"]["ai_introduced"])

    def test_social_greeting_skips_extraction_and_stays_conversational(self):
        clients = fake_clients(facts=EMPTY_FACTS)
        planner_response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content=json.dumps({
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
                "spoken_reply": "I am Saakh, an AI assistant. I am doing well, thanks for asking. How was your business today?",
            }), tool_calls=[]
        ))])
        clients["planner"] = SimpleNamespace(complete=Mock(return_value=planner_response))
        opened = self.open_session(clients)
        response = self.answer(opened["session_id"], "Hi, how are you doing?", clients)
        clients["extract"].chat.completions.assert_not_called()
        self.assertIn("doing well", response["reply_text"])
        self.assertEqual(response["timings_ms"]["extract_ms"], 0)
        self.assertGreaterEqual(response["timings_ms"]["plan_ms"], 0)

    def test_open_thread_is_asked_before_daily_check_in(self):
        debt = {"sold": [], "spent": [], "owed_to_me": [{"person": "Ravi", "amount": 200}], "dues_paid": []}
        store.save_turn_with_entries(self.founder_id, "test", "old debt", "text", debt)
        overdue = (__import__("datetime").datetime.now(INDIA_TIME).date() - timedelta(days=4)).isoformat()
        with closing(store._connect()) as db, db:
            db.execute("UPDATE open_threads SET due_on = ? WHERE founder_id = ?", (overdue, self.founder_id))
        reply = self.open_session()
        self.assertTrue(any(word in reply["reply_text"].lower()
                            for word in ("paid", "owed", "payment", "பாக்கி", "தொகை", "బాకీ")))
        self.assertEqual([chip["id"] for chip in reply["chips"]], ["yes", "no"])
        clients = fake_clients(facts=EMPTY_FACTS)
        acknowledged = self.answer(reply["session_id"], "Yes", clients)
        self.assertEqual(acknowledged["stage"], "LISTEN")
        self.assertEqual(clients["extract"].chat.completions.call_count, 0)
        entries = store.list_entries(self.founder_id)
        self.assertEqual(compute.window_totals(entries)["dues"], 0)
        self.assertEqual(sum(row["entry_type"] == "dues_paid" for row in entries), 1)
        self.assertTrue(chain.verify_chain(entries))

    def test_missing_price_and_quantity_are_filled_one_slot_at_a_time(self):
        for facts, answer, field, expected in (
            ({"sold": [{"item": "tea", "quantity": 2, "unit_price": None}],
              "spent": [], "owed_to_me": [], "dues_paid": []}, "10", "unit_price", 10),
            ({"sold": [{"item": "tea", "quantity": None, "unit_price": 10}],
              "spent": [], "owed_to_me": [], "dues_paid": []}, "2", "quantity", 2),
        ):
            with self.subTest(field=field):
                clients = fake_clients(facts=facts)
                opening = self.open_session(clients)
                clarify = self.answer(opening["session_id"], "I sold some tea", clients)
                self.assertEqual(clarify["stage"], "CLARIFY")
                filled = self.answer(opening["session_id"], answer, clients)
                self.assertEqual(filled["stage"], "CONFIRM")
                self.assertEqual(filled["facts_pending"]["sold"][0][field], expected)
                self.assertEqual(store.list_entries(self.founder_id), [])

    def test_slot_filler_rejects_wrong_field_or_multiple_json_values(self):
        slot = {"field": "unit_price"}
        self.assertIsNone(mentor.fill_one_missing_slot("10", slot,
                                                       filler=lambda _a, _s: '{"field":"quantity","value":10}'))
        self.assertIsNone(mentor.fill_one_missing_slot("10", slot,
                                                       filler=lambda _a, _s: {"field": "unit_price", "value": 10, "extra": 1}))
        self.assertEqual(mentor.fill_one_missing_slot("10", slot), {"field": "unit_price", "value": 10.0})
        self.assertIsNone(mentor.fill_one_missing_slot(
            "seven", slot, filler=lambda _a, _s: {"field": "unit_price", "value": 10},
        ))

    def test_no_discards_pending_facts_and_creates_no_turn_or_entry(self):
        clients = fake_clients(facts=FACTS)
        opening = self.open_session(clients)
        pending = self.answer(opening["session_id"], "Business note", clients)
        self.assertEqual(pending["stage"], "CONFIRM")
        self.assertTrue(pending["facts_pending"])
        self.assertEqual(store.list_entries(self.founder_id), [])
        no = self.answer(opening["session_id"], "No", clients)
        self.assertTrue(no["discarded"])
        self.assertIsNone(no["facts_pending"])
        self.assertEqual(store.list_entries(self.founder_id), [])
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns").fetchone()[0], 0)

    def test_outlier_more_than_five_times_usual_requires_confirmation(self):
        base = {"sold": [{"item": "meals", "quantity": 2, "unit_price": 10}],
                "spent": [], "owed_to_me": [], "dues_paid": []}
        store.save_turn_with_entries(self.founder_id, "test", "earlier", "text", base)
        outlier = {**base, "sold": [{"item": "meals", "quantity": 2, "unit_price": 60}]}
        clients = fake_clients(facts=outlier)
        opening = self.open_session(clients)
        pending = self.answer(opening["session_id"], "Today sale", clients)
        self.assertEqual(pending["stage"], "CONFIRM")
        self.assertTrue(pending["outlier_confirm"])
        self.assertEqual(len(store.list_entries(self.founder_id)), 1)

    def test_yes_saves_grade_c_entries_with_a_valid_chain(self):
        _opening, _pending, saved, _clients = self.confirm_facts(FACTS)
        self.assertEqual(saved["stage"], "INSIGHT")
        rows = store.list_entries(self.founder_id)
        self.assertEqual(saved["saved_entry_count"], 3)
        self.assertTrue(chain.verify_chain(rows))
        self.assertTrue(all(row["grade"] == "C" for row in rows))

    def test_append_only_dues_payment_reduces_outstanding(self):
        debt = {"sold": [], "spent": [], "owed_to_me": [{"person": "Ravi", "amount": 100}], "dues_paid": []}
        store.save_turn_with_entries(self.founder_id, "test", "debt", "text", debt)
        payment = {"sold": [], "spent": [], "owed_to_me": [], "dues_paid": [{"person": "Ravi", "amount": 40}]}
        _opening, _pending, _saved, _clients = self.confirm_facts(payment)
        self.assertEqual(compute.window_totals(store.list_entries(self.founder_id))["dues"], 60)
        rows = store.list_entries(self.founder_id)
        self.assertTrue(chain.verify_chain(rows))
        self.assertEqual(sum(row["entry_type"] == "owed_to_me" for row in rows), 1)
        self.assertEqual(sum(row["entry_type"] == "dues_paid" for row in rows), 1)

    def test_what_if_price_uses_code_computed_same_units_revenue(self):
        facts = {"sold": [{"item": "tea", "quantity": 2, "unit_price": 50}],
                 "spent": [], "owed_to_me": [], "dues_paid": []}
        opening, _pending, saved, clients = self.confirm_facts(facts)
        self.assertEqual(saved["stage"], "INSIGHT")
        reply = self.answer(opening["session_id"], "What if I raise the price by 10?", clients)
        self.assertIn("₹120", reply["reply_text"])
        self.assertTrue("same number" in reply["reply_text"] or "quantity unchanged" in reply["reply_text"])
        self.assertIn("demand", reply["reply_text"].lower())
        self.assertTrue(any(term in reply["reply_text"].lower()
                            for term in ("forecast", "does not predict", "does not estimate")))
        self.assertTrue(mentor.insight.text_is_grounded(reply["reply_text"], {
            "old_revenue": 100, "delta": 10, "units_sold": 2, "new_revenue": 120,
        }))
        lower = self.answer(opening["session_id"], "What if I lower the price by 10?", clients)
        self.assertIn("₹80", lower["reply_text"])
        self.assertIn("demand", lower["reply_text"].lower())

    def test_strict_intent_json_and_fixed_intent_list(self):
        for intent in mentor.INTENTS:
            response = mentor.classify_intent("anything", "en-IN", classifier=lambda _t, _l, val=intent: json.dumps({"intent": val, "delta": None}))
            self.assertIn(response["intent"], mentor.INTENTS)
        self.assertEqual(mentor.classify_intent("anything", "en-IN", classifier=lambda *_: '{"intent":"invented","delta":null}')["intent"], "other")
        self.assertEqual(mentor.classify_intent(
            "What if I raise the price by 5?", "en-IN",
            classifier=lambda *_: {"intent": "what_if_price", "delta": 500},
        )["intent"], "other")

    def test_followup_turn_cap_closes_and_creates_a_thread(self):
        facts = {"sold": [{"item": "tea", "quantity": 1, "unit_price": 10}],
                 "spent": [], "owed_to_me": [], "dues_paid": []}
        opening, _pending, _saved, clients = self.confirm_facts(facts)
        first = self.answer(opening["session_id"], "What should I do?", clients)
        second = self.answer(opening["session_id"], "Why?", clients)
        third = self.answer(opening["session_id"], "Something else", clients)
        self.assertEqual(first["stage"], "FOLLOW-UP")
        self.assertEqual(second["stage"], "FOLLOW-UP")
        self.assertEqual(third["stage"], "CLOSE")
        self.assertTrue(any(thread["kind"] == "suggested_action" for thread in store.list_open_threads(self.founder_id)))

    def test_selected_language_always_controls_reply(self):
        clients = fake_clients(facts=EMPTY_FACTS)
        opening = self.open_session(clients, "en-IN")
        response = self.answer(opening["session_id"], "business was slow", clients, "te-IN")
        self.assertEqual(response["language"], "te-IN")
        self.assertRegex(response["reply_text"], r"[\u0C00-\u0C7F]")
        self.assertNotRegex(response["reply_text"], r"[\u0B80-\u0BFF]")

    def test_insufficient_data_stays_honest_and_timing_is_reported(self):
        clients = fake_clients(facts=FACTS)
        opening = self.open_session(clients)
        with self.assertLogs("app.mentor", level="INFO") as logs:
            pending = self.answer(opening["session_id"], "Business note", clients)
            saved = self.answer(opening["session_id"], "Yes", clients)
        self.assertEqual(saved["insight"]["rule"], "insufficient_data")
        self.assertEqual(saved["reply_text"], "Saved your sales, expenses, customer dues.")
        self.assertIn("more days", saved["insight"]["text"].lower())
        for key in ("save", "insight"):
            self.assertIn(key, saved["timings_ms"])
        for key in ("stt_ms", "extract_ms", "plan_ms", "rewrite_ms", "tts_ms", "total_ms"):
            self.assertIn(key, saved["timings_ms"])
        self.assertIn("cost_estimate", saved)
        self.assertIn("llm_input_tokens", saved["cost_estimate"])
        self.assertIn("tts_characters", saved["cost_estimate"])
        self.assertGreater(saved["cost_estimate"]["rate_inr_per_minute"], 0)
        for stage in ("extract", "save", "insight", "tts"):
            self.assertTrue(any("Mentor stage=" + stage in line for line in logs.output))

    def test_every_template_variant_is_number_grounded_and_has_two_or_three_variants(self):
        for language, acts in mentor.TEMPLATES.items():
            for act, variants in acts.items():
                with self.subTest(language=language, act=act):
                    self.assertIn(len(variants), (2, 3))
                    for text in variants:
                        self.assertTrue(mentor.insight.text_is_grounded(text, {}), text)
                        if language == "ta-IN":
                            self.assertNotRegex(text, r"[\u0C00-\u0C7F]")
                        elif language == "te-IN":
                            self.assertNotRegex(text, r"[\u0B80-\u0BFF]")
                        else:
                            self.assertNotRegex(text, r"[\u0B80-\u0BFF\u0C00-\u0C7F]")


if __name__ == "__main__":
    unittest.main()
