"""Offline tests for the Gemini agent and founder-scoped tool dispatch."""

from datetime import timedelta
from decimal import Decimal
from io import BytesIO
import json
import re
import socket
import ssl
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app import agent, chain, context, gemini, live, mentor, store, verifier
from test_support import fake_clients


def call(name, arguments=None, call_id="call"):
    return {"steps": [{"type": "function_call", "id": call_id, "name": name,
                       "arguments": arguments or {}}]}


def answer(text):
    return {"steps": [gemini.text_step("model_output", text)]}


class Scripted:
    def __init__(self, *responses):
        self.responses, self.requests = iter(responses), []

    def __call__(self, payload):
        self.requests.append(payload)
        return next(self.responses)


SLOTS = {"order_value": 10000, "upfront_cost": 3000, "cash_on_hand": 500,
         "expected_inflows": [{"amount": 1000, "within_window": False}],
         "committed_outflows": [4300]}
ENTRIES = [{"entry_type": "sold", "item": "meals", "quantity": 25, "unit_price": 60}]


class AgentTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(store, "DB_PATH", Path(temp.name) / "synthetic.sqlite")
        db.start()
        self.addCleanup(db.stop)
        network = patch.object(gemini, "request_interaction", side_effect=AssertionError("live call"))
        network.start()
        self.addCleanup(network.stop)
        store.init_db()
        self.founder = store.get_or_create_founder("synthetic-agent", "Synthetic demo", is_demo=True)

    def run_turn(self, state, text, client, language="en-IN"):
        return agent.run(self.founder, state, text, language, client=client)

    def test_tool_loop_returns_real_answer_and_preserves_call_ids(self):
        client = Scripted(call("simulate_decision", SLOTS),
                          answer("Do not accept as-is. The gap is ₹6,800; ask for an advance."))
        text = ("For a ₹10,000 order I have ₹500, ₹1,000 coming later, ₹4,300 dues "
                "and ₹3,000 upfront. Should I take it?")
        reply, _, meta, _ = self.run_turn({}, text, client)
        self.assertIn("₹6,800", reply)
        self.assertEqual(meta["path"], "agent")
        self.assertEqual(meta["agent_rounds"], 1)
        self.assertEqual(meta["tool_results"]["simulate_decision"]["required_advance"], 6800)
        second = client.requests[1]["input"]
        self.assertTrue(any(s.get("type") == "function_result" and s["call_id"] == "call" for s in second))
        self.assertTrue(any(s.get("type") == "function_call" for s in second))

    def test_any_wording_with_the_right_facts_is_sent_as_is(self):
        question = "Ravi offers ₹10,000. I have ₹500, ₹1,000 comes later, ₹4,300 dues, ₹3,000 upfront."
        for language, wording in (
            ("en-IN", "Better not take this one as it stands. You would be short by ₹6,800."),
            ("en-IN", "I'd pass for now, or ask Ravi for ₹6,800 first."),
            ("en-IN", "Hmm, this is risky: 6800 rupees has to come from somewhere before Ravi pays."),
            ("en-IN", "Not yet! Get an advance, then say yes happily."),
            ("te-IN", "ఈ ఆర్డర్ ఇప్పుడు వద్దు అండి. ₹6,800 తక్కువ పడుతుంది."),
            ("te-IN", "ముందు రవి గారిని ₹6,800 అడ్వాన్స్ అడుగుదాం, తర్వాత ఒప్పుకుందాం."),
            ("te-IN", "కొంచెం ఆగండి. చేతిలో ₹500 మాత్రమే ఉంది, ₹6800 లోటు వస్తుంది."),
            ("ta-IN", "இப்போதைக்கு இந்த ஆர்டர் வேண்டாமே. ₹6,800 குறையும்."),
            ("ta-IN", "முதலில் ₹6,800 முன்பணம் வாங்குங்கள், பிறகு தைரியமாக எடுக்கலாம்."),
            ("ta-IN", "கொஞ்சம் பொறுங்க. கையில் ₹500 தான் இருக்கு, 6800 ரூபாய் தேவைப்படும்."),
        ):
            with self.subTest(wording=wording):
                client = Scripted(call("simulate_decision", SLOTS), answer(wording))
                reply, _, meta, _ = self.run_turn({}, question + " Should I take it?", client, language)
                self.assertEqual((reply, meta["path"], meta["reason"]), (wording, "agent", None))

    def test_recorded_figures_are_in_context_so_one_call_is_enough(self):
        day = context.today()
        for back, price, cost in ((8, 50, 400), (1, 60, 500)):
            facts = {
                "sold": [{"item": "meals", "quantity": 10, "unit_price": price}],
                "spent": [{"item": "rice", "quantity": 10, "unit": "kg", "amount": cost}],
                "owed_to_me": [{"person": "Kavya", "amount": 300}] if back == 8 else [], "dues_paid": []}
            turn = store.save_turn(self.founder, "browser", "Synthetic notes", "text", facts)
            store.save_entries(self.founder, turn, facts, (day - timedelta(days=back)).isoformat())
        client = Scripted(answer("Sales went up by ₹100. Rice costs ₹10 more per kg, and Kavya still owes ₹300."))
        _, _, meta, _ = self.run_turn({}, "How was my week?", client)
        self.assertEqual((meta["path"], meta["model_calls"], meta["agent_rounds"]), ("agent", 1, 0))
        records = context.build(self.founder)
        self.assertEqual(records["this_week_against_last_week"], {
            "sales": {"went": "up", "by": 100, "percent": 20}, "recorded_costs": {"went": "up", "by": 100, "percent": 25},
            "purchase_cost_per_unit": {"rice": {"went": "up", "by": 10, "percent": 25}}})
        self.assertEqual(context._moved(80, 100), {"went": "down", "by": 20, "percent": 20})
        self.assertEqual(records["customers_who_owe_us"],
                         [{"customer": "Kavya", "must_pay_us": 300, "days_overdue": 5}])
        self.assertIn("is not cash in hand", records["not_recorded"][0])
        self.assertEqual(records["owner"], {"name": "Synthetic demo"})
        self.assertIn('"this_week_against_last_week"', client.requests[0]["input"][0]["content"][0]["text"])

    def test_an_empty_shop_sends_no_invented_figures(self):
        founder = store.get_or_create_founder("empty", context.UNNAMED)
        self.assertEqual(agent._values(context.build(founder)), set())
        store.record_cash_position(founder, 500)
        self.assertEqual(context.build(founder), {"cash_in_hand_recorded": 500})

    def test_several_tools_can_be_called_in_one_round(self):
        both = {"steps": [*call("simulate_decision", SLOTS, "one")["steps"],
                          *call("get_overdue_dues", {}, "two")["steps"]]}
        client = Scripted(both, answer("Short by ₹6,800, and nobody is late in paying."))
        _, _, meta, _ = self.run_turn({}, "₹10,000 ₹500 ₹1,000 ₹4,300 ₹3,000; should I take it?", client)
        self.assertEqual((meta["agent_rounds"], meta["model_calls"]), (1, 2))
        self.assertEqual([s["call_id"] for s in client.requests[1]["input"] if s["type"] == "function_result"],
                         ["one", "two"])

    def test_zero_is_allowed_only_where_it_means_nothing_else_is_due(self):
        gap = {"cash_on_hand": 500, "order_upfront_cost": 3000, "committed_outflows": [0], "expected_inflows": []}
        kw = dict(founder_id=self.founder, state={}, user_text="", basis={Decimal(500), Decimal(3000)}, extras={})
        self.assertEqual(agent.dispatch("calculate_cash_gap", gap, **kw)["cash_gap"], 2500)
        self.assertEqual(agent.dispatch("calculate_cash_gap", {**gap, "cash_on_hand": 0}, **kw)["status"], "invalid")

    def test_style_examples_cover_every_language_and_hold_no_facts(self):
        tone, _, _ = agent.STYLE_EXAMPLES.partition("## Advice")
        owners = re.findall(r"^Owner: (.+)$", tone, re.M)
        replies = re.findall(r"^Saakh: (.+)$", tone, re.M)
        self.assertEqual(len(owners), len(replies))
        self.assertTrue(6 <= len(replies) <= 8)
        for script in ("[a-z]{3}", "[\u0B80-\u0BFF]", "[\u0C00-\u0C7F]"):
            self.assertGreaterEqual(sum(bool(re.match(rf"\W*{script}", r, re.I)) for r in replies), 2)
        self.assertEqual(sum(live.is_question(reply) for reply in replies), 1)
        for reply in replies:
            self.assertFalse(agent.numbers(reply), reply)
            self.assertIsNone(agent._problem(reply, set(), ""), reply)
            self.assertLessEqual(live.count_sentences(reply), 3)
        client = Scripted(answer("Hello."))
        self.run_turn({}, "Hi", client)
        self.assertIn(replies[0], client.requests[0]["system_instruction"])

    def test_advice_examples_only_say_numbers_that_were_checked(self):
        _, _, advice = agent.STYLE_EXAMPLES.partition("## Advice")
        examples = re.findall(r"^Owner: (.+)\n\[(.+)\]\nSaakh: (.+)$", advice, re.M)
        self.assertTrue(8 <= len(examples) <= 10)
        for script in ("[a-z]{3}", "[\u0B80-\u0BFF]", "[\u0C00-\u0C7F]"):
            self.assertGreaterEqual(sum(bool(re.match(rf"\W*{script}", r, re.I)) for _, _, r in examples), 2)
        for owner, checked, reply in examples:
            with self.subTest(reply=reply):
                self.assertLessEqual(agent.amounts(reply), agent.amounts(owner) | agent.amounts(checked))
                self.assertLessEqual(live.count_sentences(reply), 3)
                self.assertFalse(live.is_question(reply))

    def test_replies_are_cut_to_three_sentences_and_one_question(self):
        for text, expected in (
            ("First thing here. Second thing here. Third thing here. Fourth thing here.",
             "First thing here. Second thing here. Third thing here."),
            ("How much was the gas? How much was the rice? Add both tonight.", "How much was the gas? Add both tonight."),
            ('Send them this: "Hello to you all. Please pay this week. We need it soon. Thank you very much."',) * 2,
        ):
            with self.subTest(text=text):
                reply, _, _, _ = self.run_turn({}, "Hi", Scripted(answer(text)))
                self.assertEqual(reply, expected)
                self.assertLessEqual(live.count_sentences(reply), 3)

    def test_wrong_facts_are_rejected_in_every_language(self):
        question = "I have ₹500 and ₹3,000 is due."
        for language, wording, reason in (
            ("en-IN", "You are short by ₹2,700.", "unsupported_number:2700"),
            ("en-IN", "You are short by two thousand rupees.", "unsupported_number:2000"),
            ("en-IN", "Please ask Suresh for an advance.", "unknown_name:Suresh"),
            ("te-IN", "₹2,700 తక్కువ పడుతుంది.", "unsupported_number:2700"),
            ("te-IN", "సురేష్ గారిని అడ్వాన్స్ అడగండి.", "unknown_name:సురేష్"),
            ("en-IN", "ఇప్పుడు వద్దు అండి.", "wrong_language:write in English"),
            ("ta-IN", "₹2,700 குறைகிறது.", "unsupported_number:2700"),
            ("ta-IN", "Suresh கிட்ட, Ramesh கிட்ட கேளுங்க.", "unknown_name:Ramesh"),
        ):
            with self.subTest(wording=wording):
                client = Scripted(answer(wording), answer(wording), answer(wording))
                _, _, meta, _ = self.run_turn({}, question, client, language)
                self.assertEqual((meta["path"], meta["reason"]), ("tool_summary", reason))
                self.assertIn(reason.partition(":")[2], json.dumps(client.requests[-1], ensure_ascii=False))

    def test_names_match_across_scripts(self):
        known = "Lakshmi owes money. Anand Rice Traders"
        for text in ("Ask Lakshmi and Anand today.", "లక్ష్మి గారు, ఆనంద్ గారు ఇస్తారు.", "ముందు కస్టమర్ గారిని అడగండి."):
            self.assertEqual(verifier.unknown_names(text, known), [], text)
        self.assertEqual(verifier.unknown_names("Ask Lakshmi and Kiran. గీత గారు", known), ["Kiran", "గీత"])

    def test_tool_results_carry_an_explicit_verdict(self):
        kw = dict(founder_id=self.founder, state={}, user_text="", extras={},
                  basis={Decimal(n) for n in (500, 1000, 3000, 4300, 9000, 10000)})
        self.assertEqual(agent.dispatch("simulate_decision", SLOTS, **kw)["verdict"], {
            "affordable_now": False, "shortfall": 6800, "money_due_later": 1000, "order_covers_its_cost": True})
        gap = {"cash_on_hand": 9000, "order_upfront_cost": 3000, "committed_outflows": [],
               "expected_inflows": [{"amount": 1000, "within_window": False}]}
        self.assertEqual(agent.dispatch("calculate_cash_gap", gap, **kw)["verdict"], {
            "affordable_now": True, "shortfall": 0, "money_due_later": 1000})

    def test_number_retry_and_deterministic_summary(self):
        client = Scripted(call("simulate_decision", SLOTS), answer("The gap is ₹9,999."),
                          answer("The gap is ₹9,999."))
        reply, _, meta, _ = self.run_turn({}, "₹10,000 ₹500 ₹1,000 ₹4,300 ₹3,000", client)
        self.assertEqual(meta["path"], "tool_summary")
        self.assertIn("Do not accept", reply)
        self.assertIn("₹6,800", reply)
        self.assertIn("₹6,800", reply)
        self.assertIn("These numbers came from nobody: 9999", json.dumps(client.requests[-1]))

    def test_numeric_normalization_and_unverified_tool_arguments(self):
        self.assertEqual(agent.numbers("₹1500-లకు ₹1,00,000 ₹౨౫ ₹௬௦"),
                         {Decimal(1500), Decimal(100000), Decimal(25), Decimal(60)})
        result = agent.dispatch("simulate_decision", SLOTS, founder_id=self.founder, state={},
                                user_text="", basis={Decimal(500)}, extras={})
        self.assertEqual(result["missing_fields"], ["unverified_numbers"])

    def test_pending_never_blocks_and_compound_save_answers(self):
        state = {}
        record = Scripted(call("propose_entries", {"entries": ENTRIES}), answer("Save these details?"))
        _, _, _, extra = self.run_turn(state, "I sold 25 meals at ₹60.", record)
        self.assertTrue(extra["facts_pending"])
        self.assertFalse(store.list_entries(self.founder))
        question = Scripted(call("simulate_decision", SLOTS),
                            answer("Do not accept as-is. The gap is ₹6,800."))
        self.run_turn(state, "Should I take a ₹10,000 order? ₹500 ₹1,000 ₹4,300 ₹3,000", question)
        self.assertTrue(state["pending_facts"])
        self.assertFalse(store.list_entries(self.founder))
        compound = Scripted(call("simulate_decision", SLOTS),
                            answer("Saved. Do not accept as-is. The gap is ₹6,800."))
        reply, _, _, extra = self.run_turn(state, "Save it, but advice first. Should I take the order?", compound)
        self.assertEqual(extra["saved_entry_count"], 1)
        self.assertIn("₹6,800", reply)
        self.assertTrue(chain.verify_chain(store.list_entries(self.founder)))
        undo = Scripted(call("undo_last"), answer("Undone."))
        self.run_turn(state, "Undo", undo)
        self.assertFalse(store.list_entries(self.founder))

    def test_confirmation_and_simulated_draft_are_guarded(self):
        state = {"pending_facts": agent._pending_facts(ENTRIES), "agent_language": "en-IN"}
        extras = {}
        result = agent.dispatch("commit_pending", {}, founder_id=self.founder, state=state,
                                user_text="Should I save it?", basis=set(), extras=extras)
        self.assertEqual(result["status"], "confirmation_required")
        self.assertFalse(store.list_entries(self.founder))
        args = {"kind": "advance_request", "recipient": "customer", "facts": {"advance_amount": 6800}}
        kw = dict(founder_id=self.founder, state=state, basis={Decimal(6800)}, extras=extras)
        self.assertEqual(agent.dispatch("draft_message", args, user_text="Draft it", **kw)["status"],
                         "confirmation_required")
        self.assertNotIn("whatsapp_draft", extras)
        self.assertEqual(agent.dispatch("draft_message", {**args, "confirm": True},
                                        user_text="Yes", **kw)["status"], "ready")
        self.assertIn("₹6,800", extras["whatsapp_draft"])
        self.assertFalse(store.list_entries(self.founder))

    def test_telugu_late_inflow_is_excluded_even_if_model_marks_it_in_window(self):
        wrong = {**SLOTS, "expected_inflows": [{"amount": 1000, "within_window": True}]}
        client = Scripted(call("simulate_decision", wrong),
                          answer("ఇలాగే తీసుకోవద్దు. నగదు లోటు ₹6,800 ఉంది. అడ్వాన్స్ అడగవచ్చు."))
        text = "₹10,000 ఆర్డర్. ₹500 చేతిలో, ₹1,000 ఆలస్యంగా వస్తుంది, ₹4,300 బాకీ, ₹3,000 ముందుగా. తీసుకోవచ్చా?"
        reply, _, meta, _ = self.run_turn({}, text, client, "te-IN")
        self.assertIn("₹6,800", reply)
        self.assertEqual(meta["tool_results"]["simulate_decision"]["stance"], "do_not_accept_as_is")

    def test_telugu_credit_order_across_turns(self):
        state = {}
        turns = [
            "₹10,000 ఆర్డర్ ఉంది. కస్టమర్ తర్వాత చెల్లిస్తారు.",
            "చేతిలో ₹500 ఉంది.",
            "₹1,000 రావడానికి సమయం పడుతుంది.",
            "సప్లయర్ బాకీ ₹4,300, ముందుగా ₹3,000 చెల్లించాలి.",
        ]
        for text in turns:
            self.run_turn(state, text, Scripted(answer("సరే, అర్థమైంది.")), "te-IN")
        client = Scripted(call("simulate_decision", SLOTS),
                          answer("ఇలాగే తీసుకోవద్దు. నగదు లోటు ₹6,800 ఉంది. ₹6,800 అడ్వాన్స్ అడగవచ్చు."))
        reply, _, meta, _ = self.run_turn(state, "ఈ ఆర్డర్ తీసుకోవచ్చా?", client, "te-IN")
        self.assertEqual(meta["path"], "agent")
        self.assertIn("తీసుకోవద్దు", reply)
        self.assertIn("₹6,800", reply)
        self.assertEqual(meta["tool_results"]["simulate_decision"]["required_advance"], 6800)

    def test_tool_round_limit_and_provider_failure(self):
        client = Scripted(*(call("get_business_snapshot", {"days": 7}) for _ in range(5)))
        reply, _, meta, _ = self.run_turn({}, "Show sales", client)
        self.assertEqual(meta["agent_rounds"], 4)
        self.assertEqual(meta["path"], "tool_summary")
        self.assertIn("Recorded sales", reply)
        with patch.object(gemini, "request_interaction", side_effect=gemini.GeminiError(401, "redacted")):
            _, _, meta, _ = agent.run(self.founder, {}, "Hello", "en-IN")
        self.assertEqual(meta["reason"], "provider_http_401")

    def test_transient_503_retries_with_backoff_and_then_succeeds(self):
        responses = iter([gemini.GeminiError(503, "busy"), answer("Hello.")])
        def client(_payload):
            response = next(responses)
            if isinstance(response, Exception):
                raise response
            return response
        meter = {}
        with patch.object(agent.time, "sleep") as sleep, patch.object(agent.random, "uniform", return_value=0):
            reply, _, meta, _ = agent.run(self.founder, {}, "Hi", "en-IN", client=client, meter=meter)
        self.assertEqual(reply, "Hello.")
        self.assertEqual(meta["path"], "retry")
        self.assertEqual(meta["provider_retries"], 1)
        self.assertEqual(meter["retries"], 1)
        sleep.assert_called_once_with(1)

    def test_transient_retries_are_bounded_and_client_errors_are_not_retried(self):
        for status, expected_calls in ((503, 3), (400, 1)):
            with self.subTest(status=status):
                calls = []
                def fail(payload):
                    calls.append(payload)
                    raise gemini.GeminiError(status, "synthetic")
                with patch.object(agent.time, "sleep"), patch.object(agent.random, "uniform", return_value=0):
                    _, _, meta, _ = self.run_turn({}, "Hi", fail)
                self.assertEqual(len(calls), expected_calls)
                self.assertEqual(meta["reason"], f"provider_http_{status}")

    def test_incomplete_response_never_executes_partial_tools(self):
        partial = {"status": "incomplete", **call("propose_entries", {"entries": ENTRIES})}
        client = Scripted(partial, partial, partial)
        _, _, meta, extra = self.run_turn({}, "I sold 25 meals at ₹60.", client)
        self.assertEqual(meta["reason"], "model_incomplete")
        self.assertFalse(meta["tools_called"])
        self.assertFalse(extra["facts_pending"])

    def test_mentor_agent_integration_and_history(self):
        clients = fake_clients()
        clients.update(brain="agent", agent=Scripted(answer("Hello, how is business?")))
        founder = store.get_founder(self.founder)
        result = mentor.converse(founder, text="Hi", language="en-IN", clients=clients)
        self.assertEqual(result["turn_debug"]["path"], "agent")
        self.assertIn("agent_ms", result["timings_ms"])
        self.assertEqual(result["verifier_status"], "verified")

    def test_household_advice_rejected_and_tool_arguments_not_trusted(self):
        client = Scripted(answer("Use your family savings."), answer("Use your family savings."))
        reply, _, meta, _ = self.run_turn({}, "What should I do?", client)
        self.assertEqual(meta["path"], "tool_summary")
        self.assertIn("stay out of it", reply)
        result = agent.dispatch("propose_entries", {"entries": ENTRIES}, founder_id=self.founder,
                                state={}, user_text="If I sold 25 meals at ₹60?", basis=set(), extras={})
        self.assertEqual(result["status"], "invalid")

    @patch("app.config.GEMINI_MODEL", "gemini-3.8-flash")  # A model with a supported low level.
    def test_model_request_has_documented_fields_and_no_secret(self):
        client = Scripted(answer("Hello."))
        self.run_turn({}, "Hi", client)
        payload = client.requests[0]
        self.assertIn("system_instruction", payload)
        self.assertEqual(payload["generation_config"]["thinking_level"], "low")
        self.assertEqual({t["name"] for t in payload["tools"]}, agent.TOOL_NAMES)
        self.assertFalse(payload["store"])


class GeminiTransportTests(TestCase):
    def test_timeout_identifies_the_request_stage(self):
        for stage in ("connect", "upload", "response_headers", "response_body"):
            with self.subTest(stage=stage):
                def fail(request, timeout, progress):
                    progress["stage"] = stage
                    raise TimeoutError("private detail")
                with patch.object(gemini, "_tracked_open", side_effect=fail), patch.object(gemini.paid, "begin"):
                    with self.assertRaises(gemini.GeminiError) as caught:
                        gemini.request_interaction({}, key="synthetic")
                self.assertEqual(caught.exception.category, f"timeout_{stage}")
                self.assertNotIn("private detail", caught.exception.body)

    def test_network_check_sends_no_key(self):
        def check(request, timeout, progress):
            self.assertEqual(request.get_method(), "GET")
            self.assertIsNone(request.get_header("X-goog-api-key"))
            raise HTTPError(request.full_url, 403, "forbidden", {}, BytesIO())
        with patch.object(gemini, "_tracked_open", side_effect=check):
            self.assertEqual(gemini.check_connectivity(), 403)

    def test_transport_failures_are_distinguished_without_leaking_details(self):
        cases = ((URLError(socket.gaierror("private detail")), "dns_error"),
                 (URLError(ssl.SSLCertVerificationError("private detail")), "tls_error"),
                 (TimeoutError("private detail"), "timeout"),
                 (URLError(ConnectionRefusedError("private detail")), "connection_error"))
        for error, category in cases:
            with self.subTest(category=category):
                def fail(*args, **kwargs):
                    raise error
                with self.assertRaises(gemini.GeminiError) as caught:
                    gemini.request_interaction({}, key="synthetic", opener=fail)
                self.assertEqual(caught.exception.category, category)
                self.assertNotIn("private detail", caught.exception.body)

    def test_invalid_response_formats_are_distinguished(self):
        for raw, category in ((b"<html>sign in</html>", "invalid_json"),
                              (b"\xff", "invalid_utf8"), (b"[]", "invalid_response")):
            with self.subTest(category=category):
                with self.assertRaises(gemini.GeminiError) as caught:
                    gemini.request_interaction({}, key="synthetic", opener=lambda *a, **kw: BytesIO(raw))
                self.assertEqual(caught.exception.category, category)

    def test_thinking_configuration_uses_supported_levels(self):
        for model in ("gemini-3.8-flash", "gemini-4-hydrogen"):
            settings = gemini.generation_config(model, 512, tool_choice="any")
            self.assertEqual(settings["thinking_level"], "low")
            self.assertEqual(settings["tool_choice"], "any")
        self.assertNotIn("thinking_level", gemini.generation_config("unknown-model", 512))

    def test_error_body_redacts_key_and_request_uses_header(self):
        key = "synthetic-test-key"
        def fail(request, timeout):
            self.assertEqual(request.get_header("X-goog-api-key"), key)
            self.assertNotIn(key, request.full_url)
            raise HTTPError(request.full_url, 400, "bad", {}, BytesIO(("bad " + key).encode()))
        with self.assertRaises(gemini.GeminiError) as caught:
            gemini.request_interaction({"model": "synthetic"}, key=key, opener=fail)
        self.assertEqual(caught.exception.status, 400)
        self.assertNotIn(key, caught.exception.body)
