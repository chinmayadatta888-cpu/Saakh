"""Offline regressions for the live numeric Telugu conversation reports."""

import json
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app import chain, mentor, planner, rewriter, store, verifier
from test_support import fake_clients


def response(content=None, calls=()):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=content, tool_calls=list(calls)
    ))])


def call(name, args):
    return SimpleNamespace(id=name, function=SimpleNamespace(name=name, arguments=json.dumps(args)))


class ScriptedPlanner:
    def __init__(self, *responses):
        self.responses = iter(responses)

    def complete(self, **_kwargs):
        return next(self.responses)


class TeluguLiveRegressions(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "test.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("telugu-test", "Synthetic demo", is_demo=True)

    def test_live_amounts_and_suffixes_are_complete_tokens(self):
        cases = [
            ("ఈరోజు కొంచెం busy-గా ఉంది. మొత్తం 25 meals అమ్మాను. ఒక్కోటి ₹60.",
             "25 meals అమ్మారు, ఒక్కోటి ₹60కి.", ["25", "60"]),
            ("వంట నూనె 10 లీటర్లు ₹1500-లకు కొన్నాను. అలాగే లక్ష్మి అక్క నాకు నిన్నటిది ఇంకా ₹300 ఇవ్వాలి.",
             "నూనె 10 లీటర్లు ₹1,500కి కొన్నారు. లక్ష్మి నుంచి ₹300 రావాలి.", ["10", "1500", "300"]),
            ("₹10,000 ₹500 ₹1,000 ₹4,300 ₹3,000",
             "₹5,800కి నగదు లోటు ఉంది.", ["10000", "500", "1000", "4300", "3000"]),
        ]
        for source, reply, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(planner._numbers_in_text(source), expected)
                basis = [*expected, 5800]
                check = planner._check_reply_numbers(reply, basis)
                self.assertTrue(check.passed, check.violations)
                packet = planner.AdvicePacket([], [], "neutral", reply)
                planner._check_packet(packet, language="te-IN", user_request=source,
                                      tool_results={"simulate_decision": {"cash_gap": 5800}})
        self.assertFalse(planner._check_reply_numbers("₹5,900కి నగదు లోటు ఉంది.", [5800]).passed)
        self.assertFalse(verifier.check_numbers("₹1,500.01కి", [1500]).passed)

    def test_tamil_suffix_and_household_guard(self):
        self.assertTrue(planner._check_reply_numbers("₹1,500க்கு வாங்கினீர்கள்.", [1500]).passed)
        packet = planner.AdvicePacket([], [], "neutral", "కుటుంబ పొదుపు పెంచండి.")
        with self.assertRaisesRegex(planner.PlannerError, "household_savings"):
            planner._check_packet(packet, language="te-IN", user_request="", tool_results={})

    def test_native_entity_alias_is_preserved_but_wrong_name_is_rejected(self):
        packet = planner.AdvicePacket(
            [planner.CitedFact("owed_to_me", ["Lakshmi"])], [], "neutral",
            "Lakshmi owes ₹300.",
        )
        rewriter._verify_rewrite(packet, "లక్ష్మి ₹300 ఇవ్వాలి.", None, None, language="te-IN",
                                 tool_results={}, founder_id=self.founder_id)
        with self.assertRaisesRegex(rewriter.RewriteError, "spoken_entity_changed"):
            rewriter._verify_rewrite(packet, "రాధ ₹300 ఇవ్వాలి.", None, None, language="te-IN",
                                     tool_results={}, founder_id=self.founder_id)

    def test_ungrounded_citation_is_rejected(self):
        packet = planner.AdvicePacket(
            [planner.CitedFact("owed_to_me", ["Invented Person"])], [], "neutral",
            "లక్ష్మి ₹300 ఇవ్వాలి.",
        )
        with self.assertRaisesRegex(planner.PlannerError, "entities"):
            planner._check_packet(packet, language="te-IN", user_request="లక్ష్మి ₹300 ఇవ్వాలి.",
                                  tool_results={})

    def test_function_hall_gap_uses_python_even_if_model_omits_warning(self):
        store.record_cash_position(self.founder_id, 500)
        due = (mentor._today_india() + timedelta(days=1)).isoformat()
        store.add_business_commitment(self.founder_id, "expected_cash_in", 1000, due_on=due)
        store.add_business_commitment(self.founder_id, "supplier_due", 4300, due_on=due)
        request = ("పెళ్లి హాల్ ఆర్డర్ తీసుకోవచ్చా? కస్టమర్ ₹10,000 ఇస్తారు, 10 రోజుల్లో. "
                   "నా దగ్గర ₹500, రావాల్సింది ₹1,000, ఖర్చులు ₹4,300, ఆర్డర్ ఖర్చు ₹3,000 "
                   "3 రోజుల్లో చెల్లించాలి. అడ్వాన్స్ అడగాలా?")
        client = ScriptedPlanner(
            response(calls=[call("simulate_decision", {"order_cost": 3000, "customer_payment_amount": 10000,
                                                       "customer_payment_days": 10, "supplier_due_days": 3})]),
            response(calls=[call("draft_message", {"recipient": "customer"})]),
            response(json.dumps({"spoken_reply": "ముందస్తు చెల్లింపు అడగవచ్చు."}, ensure_ascii=False)),
        )
        result = planner.plan_advice(self.founder_id, language="te-IN", user_request=request,
                                     offline_context={}, offline_reply="offline", client=client)
        self.assertEqual(result["verifier_status"], "verified")
        self.assertEqual(result["tool_results"]["simulate_decision"]["cash_gap"], 5800)
        self.assertIn("₹5,800", result["packet"]["spoken_reply"])
        self.assertIn("అడగ", result["packet"]["spoken_reply"])
        self.assertIn("draft_message", result["tool_results"])

    def test_new_facts_queue_until_explicit_save(self):
        first = {"sold": [{"item": "meals", "quantity": 25, "unit_price": 60}],
                 "spent": [], "owed_to_me": [], "dues_paid": []}
        second = {"sold": [], "spent": [{"item": "oil", "quantity": 10, "unit": "litre", "amount": 1500}],
                  "owed_to_me": [{"person": "Lakshmi", "amount": 300}], "dues_paid": []}
        clients = fake_clients(completions=[json.dumps(first), json.dumps(second)])
        founder = store.get_founder(self.founder_id)
        opened = mentor.converse(founder, text="", language="te-IN", clients=clients)
        pending = mentor.converse(founder, session_id=opened["session_id"],
                                  text="ఈరోజు కొంచెం busy-గా ఉంది. మొత్తం 25 meals అమ్మాను. ఒక్కోటి ₹60.",
                                  language="te-IN", clients=clients)
        updated = mentor.converse(founder, session_id=opened["session_id"],
                                  text="వంట నూనె 10 లీటర్లు ₹1500-లకు కొన్నాను. అలాగే లక్ష్మి అక్క నాకు నిన్నటిది ఇంకా ₹300 ఇవ్వాలి.",
                                  language="te-IN", clients=clients)
        self.assertEqual(pending["stage"], "CONFIRM")
        self.assertEqual(updated["stage"], "CONFIRM")
        self.assertFalse(store.list_entries(self.founder_id))
        saved = mentor.converse(founder, session_id=opened["session_id"], text="సేవ్ చేయండి",
                                language="te-IN", clients=clients)
        self.assertEqual(saved["saved_entry_count"], 3)
        self.assertNotIn("?", saved["reply_text"])
        self.assertTrue(chain.verify_chain(store.list_entries(self.founder_id)))
