"""Free regression coverage for the router, dispatcher and composer."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app import chain, decision_tools, store, turn_engine as engine, usage, verifier
from test_support import fake_clients
from app import mentor


def route(intent, slots=None, save=False):
    return {"intent": intent, "save_requested": save, "slots": slots or {}}


def packet(text, stance="do_not_accept_as_is"):
    return {"cited_facts": [], "allowed_missing_claims": [],
            "decision_stance": stance, "spoken_reply": text}


def response(value):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps(value, ensure_ascii=False), tool_calls=[]
    ))])


class Client:
    def __init__(self, *values):
        self.values = iter(values)
        self.calls = []

    def structured(self, *, messages):
        self.calls.append(messages)
        return response(next(self.values))


SLOTS = {"order_value": 10000, "upfront_cost": 3000, "cash_on_hand": 500,
         "expected_inflows": [{"amount": 1000, "within_window": False}],
         "committed_outflows": [4300], "customer_pay_days": 10}
GOOD = packet("Do not accept as-is. The cash gap is {cash_gap}. "
              "You could ask for an advance of {required_advance}.")


class TurnEngineTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        p = patch.object(store, "DB_PATH", Path(temp.name) / "test.db")
        p.start()
        self.addCleanup(p.stop)
        store.init_db()
        self.founder = store.get_or_create_founder("synthetic-engine", "Synthetic demo", is_demo=True)

    def run_turn(self, state, text, client, language="en-IN", **clients):
        return engine.run_turn(self.founder, state, text, language,
                               {"turn_engine": client, **clients}, usage.empty_token_usage())

    def test_timeline_excludes_late_inflows_and_rounds_advance_up(self):
        result = decision_tools.cashflow_timeline(SLOTS)
        self.assertEqual((result["cash_gap"], result["required_advance"]), (6800, 6800))
        self.assertEqual(result["stance"], "do_not_accept_as_is")
        included = {**SLOTS, "expected_inflows": [{"amount": 1000, "within_window": True}]}
        self.assertEqual(decision_tools.cashflow_timeline(included)["cash_gap"], 5800)
        rounded = decision_tools.cashflow_timeline({**SLOTS, "upfront_cost": 3001})
        self.assertEqual(rounded["required_advance"], 6900)

    def test_late_inflow_corrects_existing_scenario_even_if_router_omits_it(self):
        state = {"scenario_state": {**SLOTS, "expected_inflows": [
            {"amount": 1000, "within_window": True}]}}
        client = Client(route("answer_slot"), GOOD)
        reply, _, debug, _ = self.run_turn(state, "The ₹1,000 will take time.", client)
        self.assertFalse(state["scenario_state"]["expected_inflows"][0]["within_window"])
        self.assertEqual(debug["tool_results"]["cashflow_timeline"]["cash_gap"], 6800)
        self.assertIn("₹6,800", reply)

    def test_telugu_five_turns_keep_scenario_and_answer(self):
        client = Client(
            route("ask_decision", {"order_value": 10000, "customer_pay_days": 10}),
            route("answer_slot", {"cash_on_hand": 500}),
            route("answer_slot", {"expected_inflows": [{"amount": 1000, "within_window": False}]}),
            route("answer_slot", {"committed_outflows": [4300], "upfront_cost": 3000}),
            packet("ఇలాగే ఆర్డర్ తీసుకోవద్దు. నగదు లోటు {cash_gap} ఉంది. "
                   "{required_advance} అడ్వాన్స్ అడగవచ్చు."),
            route("ask_decision"),
            packet("ఇలాగే ఆర్డర్ తీసుకోవద్దు. నగదు లోటు {cash_gap} ఉంది. "
                   "{required_advance} అడ్వాన్స్ అడగవచ్చు."),
        )
        texts = ["₹10,000 ఆర్డర్, 10 రోజుల్లో చెల్లిస్తారు.", "చేతిలో ₹500 ఉంది.",
                 "₹1,000 రావాలి, కానీ సమయం పడుతుంది.",
                 "సప్లయర్ బాకీలు ₹4,300. ముందుగా ₹3,000 చెల్లించాలి.",
                 "ఈ ఆర్డర్ తీసుకోవచ్చా లేదా?"]
        state = {}
        for text in texts:
            reply, _, debug, _ = self.run_turn(state, text, client, "te-IN")
        self.assertEqual(debug["path"], "composer")
        self.assertIn("₹6,800", reply)
        self.assertIn("తీసుకోవద్దు", reply)
        self.assertFalse(store.list_entries(self.founder))
        self.assertEqual(state["scenario_state"], SLOTS)

    def test_faulty_composer_retries_then_renders_real_result(self):
        result = decision_tools.cashflow_timeline(SLOTS)
        for bad in ("I will calculate the cash gap.", "Do not accept. Cash gap is ₹6800.",
                    "Do not accept. Cash gap is ₹౬౮౦౦.",
                    "Do not accept. Ask for an advance of {cash_gap}.",
                    "Do not accept. Cash gap is {unknown}.",
                    "Do not accept. Cash gap is six thousand."):
            with self.subTest(bad=bad):
                client = Client(packet(bad), packet(bad))
                reply, path, status, _, reason = engine.compose(result, "en-IN", client, usage.empty_token_usage())
                self.assertEqual((path, status), ("fallback", "fallback"))
                self.assertEqual(len(client.calls), 2)
                self.assertTrue(reason)
                self.assertIn("₹6,800", reply)
                self.assertIn("Do not accept", reply)

    def test_composer_retry_feedback_and_safety(self):
        result = decision_tools.cashflow_timeline(SLOTS)
        client = Client(packet("I will calculate the cash gap."), GOOD)
        reply, path, status, _, _ = engine.compose(result, "en-IN", client, usage.empty_token_usage())
        self.assertEqual((path, status), ("retry", "verified"))
        self.assertIn("₹6,800", reply)
        self.assertIn("promise_without_result", client.calls[1][1]["content"])
        with self.assertRaisesRegex(engine.TurnError, "household_savings"):
            engine.verify_composition(packet("Do not accept. Cash gap {cash_gap}. "
                                             "Use household savings."), result, "en-IN")
        with self.assertRaisesRegex(engine.TurnError, "unknown_citation"):
            engine.verify_composition({**GOOD, "cited_facts": [{"fact_id": "invented", "entities": []}]},
                                      result, "en-IN")

    def test_pending_save_does_not_block_decision_and_compound_does_both(self):
        facts = {"sold": [{"item": "meals", "quantity": 25, "unit_price": 60}],
                 "spent": [], "owed_to_me": [], "dues_paid": []}
        extract_client = fake_clients(facts=facts)["extract"]
        client = Client(route("record_day"), route("ask_decision"), GOOD,
                        route("ask_decision", save=True), GOOD, route("undo"))
        state = {"scenario_state": SLOTS}
        self.run_turn(state, "I sold 25 meals at ₹60", client, extract=extract_client)
        self.assertFalse(store.list_entries(self.founder))
        reply, _, debug, _ = self.run_turn(state, "Should I take the order or not?", client)
        self.assertIn("₹6,800", reply)
        self.assertEqual(debug["intent"], "ask_decision")
        self.assertTrue(state["pending_facts"])
        _, _, _, extra = self.run_turn(state, "Save it, but advice first. Should I take the order?", client)
        self.assertEqual(extra["saved_entry_count"], 1)
        self.assertTrue(chain.verify_chain(store.list_entries(self.founder)))
        self.assertIsNone(state["pending_facts"])
        _, _, _, extra = self.run_turn(state, "Undo", client)
        self.assertTrue(extra["undo_result"]["chain_valid"])
        self.assertFalse(store.list_entries(self.founder))

    def test_no_discards_and_draft_requires_confirmation(self):
        state = {"pending_facts": {"sold": [{"item": "tea", "quantity": 2, "unit_price": 10}]},
                 "pending_transcript": "synthetic", "scenario_state": SLOTS}
        client = Client(route("confirm_no"), route("request_draft"), route("confirm_yes"))
        self.run_turn(state, "No", client)
        self.assertIsNone(state["pending_facts"])
        _, _, debug, extra = self.run_turn(state, "Draft the advance request", client)
        self.assertIn("draft_preview", extra)
        self.assertNotIn("whatsapp_draft", extra)
        self.assertIn("draft_message", debug["tools_called"])
        _, _, _, extra = self.run_turn(state, "Yes", client)
        self.assertIn("₹6,800", extra["whatsapp_draft"])

    def test_decision_cues_never_save_hypotheticals_in_three_languages(self):
        for language, text in (("en-IN", "Should I take the order?"),
                               ("te-IN", "ఈ ఆర్డర్ తీసుకోవచ్చా?"),
                               ("ta-IN", "இந்த ஆர்டரை ஏற்கலாமா?")):
            with self.subTest(language=language):
                client = Client(route("record_day"))
                _, _, debug, _ = self.run_turn({"scenario_state": SLOTS}, text, client, language)
                self.assertEqual(debug["intent"], "ask_decision")
                self.assertFalse(store.list_entries(self.founder))

    def test_normalization_and_missing_field_question(self):
        self.assertEqual(engine.planner._numbers_in_text("₹1500-లకు 10,000 ₹ 4300 ₹1,00,000"),
                         ["1500", "10000", "4300", "100000"])
        result = decision_tools.cashflow_timeline({"order_value": 10000})
        self.assertEqual(result["missing_fields"][0], "upfront_cost")
        self.assertEqual(engine.render_decision(result, "en-IN"), "What must you pay upfront?")
        self.assertFalse(verifier.check_numbers("₹6,900కి", [6800]).passed)

    def test_live_script_reserves_against_configured_token_rates(self):
        from app import config
        from scripts.live_pushback import BudgetClient

        client = BudgetClient(Client(GOOD), config, 0.1)
        client.structured(messages=[{"role": "user", "content": "Synthetic example"}])
        self.assertGreater(client.estimated, 0)
        with self.assertRaisesRegex(RuntimeError, "Estimated spend limit"):
            client.reserve(1)

    def test_live_mentor_uses_engine_and_exposes_debug(self):
        clients = fake_clients()
        clients["turn_engine"] = Client(route("ask_decision", SLOTS), GOOD)
        founder = store.get_founder(self.founder)
        opened = mentor.converse(founder, text="", language="en-IN", clients=clients)
        reply = mentor.converse(founder, session_id=opened["session_id"],
                                text="Should I take the order? ₹10,000 ₹3,000 ₹500 ₹1,000 ₹4,300 10",
                                language="en-IN", clients=clients)
        self.assertEqual(reply["turn_debug"]["intent"], "ask_decision")
        self.assertEqual(reply["verifier_status"], "verified")
        self.assertIn("₹6,800", reply["reply_text"])
