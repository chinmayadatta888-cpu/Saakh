import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app import mentor, planner, store
from test_support import FACTS, fake_clients


def response(*, content=None, calls=None):
    message = SimpleNamespace(content=content, tool_calls=calls or [])
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def tool_call(name, arguments, call_id):
    function = SimpleNamespace(name=name, arguments=json.dumps(arguments))
    return SimpleNamespace(id=call_id, function=function)


class FakePlanner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("Unexpected planner request")
        return self.responses.pop(0)


class PlannerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "planner.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("planner-founder", "Synthetic shop", is_demo=True)
        store.record_cash_position(self.founder_id, 500)
        store.add_business_commitment(self.founder_id, "expected_cash_in", 1000, due_on="2026-12-03", party="Customer")
        store.add_business_commitment(self.founder_id, "supplier_due", 4000, due_on="2026-12-05", party="Supplier")
        store.add_business_commitment(self.founder_id, "expected_cash_out", 300, due_on="2026-12-06")
        self.request = (
            "Can I accept this credit order? The order cost is 3000, the customer pays 10000 in 10 days, "
            "and the supplier bill is due in 3 days. Please draft an advance request to the supplier."
        )

    def test_planner_runs_tools_verifies_reply_and_returns_cash_gap_draft(self):
        packet = {
            "cited_facts": [
                {"fact_id": "simulate_decision.cash_gap", "entities": []},
                {"fact_id": "draft_message.advance_amount", "entities": []},
            ],
            "allowed_missing_claims": [],
            "decision_stance": "warn",
            "spoken_reply": (
                "I am Saakh, an AI assistant. The known cash gap is ₹5,800. "
                "I prepared a WhatsApp advance request draft. You decide whether to use it."
            ),
        }
        client = FakePlanner([
            response(calls=[tool_call("simulate_decision", {
                "order_cost": 3000, "customer_payment_amount": 10000,
                "customer_payment_days": 10, "supplier_due_days": 3,
            }, "sim-1")]),
            response(calls=[tool_call("draft_message", {"recipient": "supplier"}, "draft-1")]),
            response(content=json.dumps(packet)),
        ])
        result = planner.plan_advice(
            self.founder_id, language="en-IN", user_request=self.request,
            offline_context={}, offline_reply="I could not explain this business record. Please try again.",
            client=client,
        )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertEqual(result["tool_results"]["simulate_decision"]["cash_gap"], 5800)
        self.assertIn("₹5,800", result["tool_results"]["draft_message"]["message"])
        self.assertEqual(len(client.calls), 3)
        self.assertTrue(all(call["tool_choice"] == "auto" for call in client.calls))
        self.assertEqual({check["name"] for check in result["verifier_checks"]},
                         {"numbers", "entities", "false_absence", "polarity"})

    def test_verification_failure_retries_once_then_accepts_clean_packet(self):
        bad = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I am Saakh, an AI assistant. Your sales total is 999999.",
        }
        good = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I am Saakh, an AI assistant. I checked the recorded business details. You decide what to do next.",
        }
        client = FakePlanner([response(content=json.dumps(bad)), response(content=json.dumps(good))])
        result = planner.plan_advice(
            self.founder_id, language="en-IN", user_request="Please review this business day.",
            offline_context={}, offline_reply="Offline template.", client=client,
        )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertEqual(result["retries"], 1)
        self.assertEqual(len(client.calls), 2)

    def test_second_verification_failure_uses_offline_template(self):
        bad = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I am Saakh, an AI assistant. The unsupported amount is 999999.",
        }
        client = FakePlanner([response(content=json.dumps(bad)), response(content=json.dumps(bad))])
        result = planner.plan_advice(
            self.founder_id, language="en-IN", user_request="Review my business note.",
            offline_context={}, offline_reply="I could not explain this business record. Please try again.",
            client=client,
        )
        self.assertEqual(result["verifier_status"], "fallback")
        self.assertEqual(result["packet"]["spoken_reply"], "I could not explain this business record. Please try again.")
        self.assertEqual(len(client.calls), 2)

    def test_mentor_turn_exposes_verifier_status_and_planner_latency(self):
        replies = [{
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I am Saakh, an AI assistant. I checked the business entries you confirmed. You decide what to do next.",
        }]
        fake_planner = FakePlanner([response(content=json.dumps(replies[0]))])
        clients = fake_clients(facts=FACTS)
        clients["planner"] = fake_planner
        founder = store.get_founder(self.founder_id)
        opening = mentor.converse(founder, text="", language="en-IN", clients=clients)
        pending = mentor.converse(founder, session_id=opening["session_id"],
                                  text="Today was a business day", language="en-IN", clients=clients)
        self.assertEqual(pending["stage"], "CONFIRM")
        saved = mentor.converse(founder, session_id=opening["session_id"],
                                text="Yes", language="en-IN", clients=clients)
        self.assertEqual(saved["verifier_status"], "verified")
        self.assertIn("planner", saved["timings_ms"])
        self.assertEqual(saved["reply_text"], replies[0]["spoken_reply"])
        self.assertTrue(saved["verifier_checks"])


if __name__ == "__main__":
    unittest.main()
