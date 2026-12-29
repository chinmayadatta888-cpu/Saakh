import json
import tempfile
import unittest
from copy import deepcopy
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
        self.calls.append(deepcopy(kwargs))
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
                         {"numbers", "household_savings", "language"})

    def test_natural_empathy_and_one_question_pass_without_ai_disclosure_repeat(self):
        packet = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I heard the ₹200 milk expense. I still need the tea details. About how many cups did you sell, and what do you usually charge for one?",
        }
        client = FakePlanner([response(content=json.dumps(packet))])
        request = "I sold some tea cups, forgot the rate, and spent ₹200 on milk."
        result = planner.plan_advice(
            self.founder_id, language="en-IN", user_request=request,
            offline_context={"stage": "CLARIFY"}, offline_reply="I may have missed one detail.",
            current_state={"confirmed_recent_entries": []}, pending_facts={
                "sold": [{"item": "tea cups", "quantity": None, "unit_price": None}],
                "spent": [{"item": "milk", "amount": 200}],
            }, grounding_text=request, require_disclosure=False, client=client,
        )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertIn("₹200", result["packet"]["spoken_reply"])
        self.assertEqual(planner._numbers_in_text(result["packet"]["spoken_reply"]), ["200"])
        self.assertNotIn("AI assistant", result["packet"]["spoken_reply"])
        self.assertEqual(len(client.calls), 1)

    def test_plain_greeting_is_accepted_without_template_fallback(self):
        client = FakePlanner([response(content="Hi! I'm doing well, thanks for asking. How is your day going?")])
        with self.assertLogs("app.planner", level="INFO") as logs:
            result = planner.plan_advice(
                self.founder_id, language="en-IN", user_request="Hi, how are you doing?",
                offline_context={"stage": "LISTEN"},
                offline_reply="I may have missed one detail. Could you tell me a little more?",
                require_disclosure=False, client=client,
            )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertIn("thanks for asking", result["packet"]["spoken_reply"])
        self.assertTrue(any("json parse_failed=true recovered_as_plain_text=true" in line.lower()
                            for line in logs.output))
        self.assertEqual(len(client.calls), 1)

    def test_malformed_json_logs_parse_failure_then_retries(self):
        clean = "I heard you. What would be most useful to discuss?"
        client = FakePlanner([response(content="{broken json"), response(content=clean)])
        with self.assertLogs("app.planner", level="WARNING") as logs:
            result = planner.plan_advice(
                self.founder_id, language="en-IN", user_request="How are things?",
                offline_context={}, offline_reply="offline", require_disclosure=False,
                client=client,
            )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertIn("json_parse_failed=true", "\n".join(logs.output).lower())
        self.assertIn("reason=json_parse_failed", "\n".join(logs.output))
        self.assertEqual(len(client.calls), 2)

    def test_api_exception_reason_is_logged_without_credentials(self):
        class BrokenClient:
            def complete(self, **_kwargs):
                raise RuntimeError("HTTP 503: provider unavailable")

        with self.assertLogs("app.planner", level="WARNING") as logs:
            result = planner.plan_advice(
                self.founder_id, language="en-IN", user_request="Hi",
                offline_context={}, offline_reply="I hear you. What would help to discuss?",
                require_disclosure=False, client=BrokenClient(),
            )
        self.assertEqual(result["verifier_status"], "fallback")
        self.assertIn("HTTP 503: provider unavailable", "\n".join(logs.output))
        self.assertEqual(len([line for line in logs.output if "Planner attempt failed" in line]), 2)

    def test_current_daily_facts_with_names_and_amounts_pass_verification(self):
        request = "25 meals for ₹60, oil 10 liters for ₹1500, Lakshmi ₹300"
        facts = {
            "sold": [{"item": "meals", "quantity": 25, "unit_price": 60}],
            "spent": [{"item": "oil", "quantity": 10, "unit": "liters", "amount": 1500}],
            "owed_to_me": [{"person": "Lakshmi", "amount": 300}],
        }
        packet = planner.AdvicePacket(
            [], [], "neutral",
            "I heard 25 meals at ₹60 each, 10 liters of oil for ₹1,500, and ₹300 from Lakshmi. Is that right?",
        )
        checks = planner._check_packet(
            packet, language="en-IN", user_request=request, grounding_text=request,
            tool_results={}, require_disclosure=False,
            allowed_language_entities=planner._context_entities(facts),
        )
        self.assertTrue(all(check["passed"] for check in checks))
        self.assertEqual({check["name"] for check in checks},
                         {"numbers", "household_savings", "language"})

    def test_tamil_english_and_telugu_english_loanwords_pass_language_check(self):
        cases = (
            (
                "இன்று order இருக்கு, cash குறைவு. Supplier advance கேட்டார்.",
                "ta-IN",
                "இந்த order-க்கு cash குறைவாக இருக்கிறது. Supplier-ிடம் advance கேட்பது ஒரு வழி.",
                "ta-en-mixed",
            ),
            (
                "ఈ order ఉంది, cash తక్కువ. Supplier advance అడిగారు.",
                "te-IN",
                "ఈ order కోసం cash తక్కువగా ఉంది. Supplier ను advance గురించి అడగవచ్చు.",
                "te-en-mixed",
            ),
        )
        for current, language, reply, expected_mix in cases:
            with self.subTest(language=language):
                self.assertEqual(planner.detect_code_mix(current, language), expected_mix)
                terms = planner.code_mix_loanwords(current)
                self.assertIn("order", terms)
                self.assertIn("cash", terms)
                packet = planner.AdvicePacket([], [], "neutral", reply)
                checks = planner._check_packet(
                    packet, language=language, user_request=current, tool_results={},
                    allowed_code_mix_terms=terms,
                )
                self.assertTrue(all(check["passed"] for check in checks))

    def test_planner_prompt_marks_mixed_language_and_serious_tone_rules(self):
        packet = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "caution",
            "spoken_reply": "இந்த order-க்கு cash குறைவாக இருக்கிறது. மேலும் என்ன தெரியும் என்று சொல்லுங்கள்.",
        }
        current = "இன்று order இருக்கு, cash tight. Supplier advance கேட்டார்."
        client = FakePlanner([response(content=json.dumps(packet, ensure_ascii=False))])
        result = planner.plan_advice(
            self.founder_id, language="ta-IN", user_request=current,
            offline_context={"stage": "FOLLOW-UP"}, offline_reply="offline",
            require_disclosure=False, client=client,
        )
        self.assertEqual(result["verifier_status"], "verified")
        system = client.calls[0]["messages"][0]["content"]
        self.assertIn("Mirror the founder's English business loanwords", system)
        self.assertIn("calm, direct and serious", system)
        self.assertIn("no jokes", system)
        payload = json.loads(client.calls[0]["messages"][-1]["content"])
        self.assertEqual(payload["current_turn_code_mix"], "ta-en-mixed")
        self.assertEqual(payload["business_loanwords_to_mirror"], ["order", "cash", "supplier", "advance"])

    def test_planner_logs_current_turn_separately_from_older_history(self):
        current = "Should I accept the wedding hall order?"
        client = FakePlanner([response(content="Let's look at the order you just mentioned.")])
        with self.assertLogs("app.planner", level="INFO") as logs:
            result = planner.plan_advice(
                self.founder_id, language="en-IN", user_request=current,
                conversation_history=[
                    {"role": "user", "content": "How many tea cups did I sell?"},
                    {"role": "assistant", "content": "What do you usually charge?"},
                ],
                offline_context={"stage": "CLARIFY"}, offline_reply="offline",
                grounding_text=current, require_disclosure=False, client=client,
            )
        self.assertEqual(result["verifier_status"], "verified")
        self.assertTrue(any("current_user_turn=" in line and "Should I accept" in line
                            and "tea cups" in line for line in logs.output))
        request = json.loads(client.calls[0]["messages"][-1]["content"])
        self.assertEqual(request["CURRENT_USER_MESSAGE_TO_ANSWER_NOW"], current)
        self.assertTrue(request["older_history_is_context_only"])

    def test_cash_gap_question_after_incomplete_tea_turn_answers_current_request(self):
        tea_facts = {
            "sold": [{"item": "tea cups", "quantity": None, "unit_price": None}],
            "spent": [{"item": "milk", "quantity": 1, "unit": "litre", "amount": 200}],
            "owed_to_me": [], "dues_paid": [],
        }
        opening_packet = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I’m Saakh, an AI assistant. How did business go today?",
        }
        tea_packet = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I heard ₹200 for milk. Roughly how many tea cups did you sell, and what do you usually charge per cup?",
        }
        cash_gap_message = (
            "I have ₹500 cash, ₹1,000 expected in, and ₹4,300 existing outflows. "
            "Should I accept the wedding-hall order for ₹3,000 due in 3 days if the customer "
            "pays ₹10,000 in 10 days? Please draft an advance request."
        )
        client = FakePlanner([
            response(content=json.dumps(opening_packet, ensure_ascii=False)),
            response(content=json.dumps(tea_packet, ensure_ascii=False)),
            response(calls=[tool_call("simulate_decision", {
                "order_cost": 3000, "customer_payment_amount": 10000,
                "customer_payment_days": 10, "supplier_due_days": 3,
            }, "sim-current")]),
            response(calls=[tool_call("draft_message", {"recipient": "customer"}, "draft-current")]),
            response(content="The order leaves a cash gap of ₹5,800 before the customer payment. I drafted an advance request you can review."),
        ])
        clients = fake_clients(facts=tea_facts)
        clients["planner"] = client
        founder = store.get_founder(self.founder_id)

        opened = mentor.converse(founder, text="", language="en-IN", clients=clients)
        tea = mentor.converse(
            founder, session_id=opened["session_id"],
            text="I sold some tea cups, forgot the rate, and spent ₹200 on milk.",
            language="en-IN", clients=clients,
        )
        self.assertEqual(tea["stage"], "CLARIFY")
        cash = mentor.converse(
            founder, session_id=opened["session_id"], text=cash_gap_message,
            language="en-IN", clients=clients,
        )

        self.assertEqual(cash["verifier_status"], "verified")
        self.assertIn("cash gap", cash["reply_text"].lower())
        self.assertIn("₹5,800", cash["reply_text"])
        self.assertNotIn("tea cup", cash["reply_text"].lower())
        self.assertEqual(cash["planner_tool_results"]["simulate_decision"]["cash_gap"], 5800)
        first_cash_call = client.calls[2]
        payload = json.loads(first_cash_call["messages"][-1]["content"])
        self.assertEqual(payload["CURRENT_USER_MESSAGE_TO_ANSWER_NOW"], cash_gap_message)
        self.assertEqual(payload["pending_extracted_facts_not_yet_saved"], {})
        self.assertTrue(any(item["role"] == "user" and "tea cups" in item["content"]
                            for item in first_cash_call["messages"][:-1]))
        simulation_call = first_cash_call["messages"][-1]
        self.assertEqual(simulation_call["role"], "user")

    def test_verifier_still_rejects_household_savings_advice_and_broken_language(self):
        household = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "I think you should use household savings for this business expense.",
        }
        broken = {
            "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
            "spoken_reply": "நான் Saakh AI assistant. இது சரி.",
        }
        for packet, language, rule in (
            (household, "en-IN", "household_savings"),
            (broken, "ta-IN", "language"),
        ):
            client = FakePlanner([response(content=json.dumps(packet)), response(content=json.dumps(packet))])
            with self.assertLogs("app.planner", level="WARNING") as logs:
                result = planner.plan_advice(
                    self.founder_id, language=language, user_request="Review this business detail.",
                    offline_context={}, offline_reply="I may have missed one detail.",
                    require_disclosure=False, client=client,
                )
            self.assertEqual(result["verifier_status"], "fallback")
            self.assertIn(f"verifier_rule={rule}", "\n".join(logs.output))
            self.assertEqual(len(client.calls), 2)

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
            "spoken_reply": "I checked the business entries you confirmed. You decide what to do next.",
        }] * 3
        fake_planner = FakePlanner([response(content=json.dumps(item)) for item in replies])
        clients = fake_clients(facts=FACTS)
        clients["planner"] = fake_planner
        founder = store.get_founder(self.founder_id)
        opening = mentor.converse(founder, text="", language="en-IN", clients=clients)
        pending = mentor.converse(founder, session_id=opening["session_id"],
                                  text="Today was a business day", language="en-IN", clients=clients)
        self.assertEqual(pending["stage"], "CONFIRM")
        saved = mentor.converse(founder, session_id=opening["session_id"],
                                text="Yes", language="en-IN", clients=clients)
        self.assertIn("AI assistant", opening["reply_text"])
        self.assertNotIn("AI assistant", pending["reply_text"])
        self.assertEqual(saved["verifier_status"], "verified")
        self.assertIn("planner", saved["timings_ms"])
        self.assertNotIn("AI assistant", saved["reply_text"])
        self.assertIn("I checked the business entries", saved["reply_text"])
        self.assertTrue(saved["verifier_checks"])
        self.assertEqual(fake_planner.calls[0]["messages"][0]["role"], "system")
        self.assertIn("warm, sharp", fake_planner.calls[0]["messages"][0]["content"])
        self.assertTrue(any(message["role"] == "assistant" for message in fake_planner.calls[1]["messages"]))
        self.assertEqual(saved["rewrite_status"], "skipped_en")

    def test_tea_cups_missing_rate_turn_gets_natural_reply_without_invented_price(self):
        facts = {
            "sold": [{"item": "tea cups", "quantity": None, "unit_price": None}],
            "spent": [{"item": "milk", "quantity": 1, "unit": "litre", "amount": 200}],
            "owed_to_me": [], "dues_paid": [],
        }
        packets = [
            {
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
                "spoken_reply": "I’m Saakh, an AI assistant. Tell me what happened in the business today.",
            },
            {
                "cited_facts": [], "allowed_missing_claims": [], "decision_stance": "neutral",
                "spoken_reply": "I heard the ₹200 milk expense. About how many tea cups did you sell, and what do you usually charge for one?",
            },
        ]
        fake_planner = FakePlanner([response(content=json.dumps(item)) for item in packets])
        clients = fake_clients(facts=facts)
        clients["planner"] = fake_planner
        founder = store.get_founder(self.founder_id)
        opening = mentor.converse(founder, text="", language="en-IN", clients=clients)
        pending = mentor.converse(
            founder, session_id=opening["session_id"],
            text="I sold some tea cups, don't remember the rate, and spent ₹200 on milk.",
            language="en-IN", clients=clients,
        )
        reply = pending["reply_text"]
        self.assertEqual(pending["stage"], "CLARIFY")
        self.assertIn("₹200 milk expense", reply)
        self.assertIn("how many tea cups", reply.lower())
        self.assertIn("usually charge", reply.lower())
        self.assertEqual(planner._numbers_in_text(reply), ["200"])
        self.assertNotIn("say reason", reply.lower())
        self.assertNotIn("price change calculation", reply.lower())
        self.assertEqual(len(fake_planner.calls), 2)
        self.assertTrue(any(item["role"] == "assistant" for item in fake_planner.calls[1]["messages"]))


if __name__ == "__main__":
    unittest.main()
