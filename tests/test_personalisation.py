"""Preferences and greetings in real calls: in the same reply, in later calls, and after a restart."""

import json
import os
from datetime import timedelta
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app import agent, context, erase, greetings, household, live, memory, names, preferences, store
from test_agent import Scripted, answer, call
from test_persona import PersonaCase

ROOT = Path(__file__).resolve().parent.parent


def prompt_of(payload):
    return payload["system_instruction"]


class SameReplyTests(PersonaCase):
    def setUp(self):
        super().setUp()
        self.token = self.agree()["browser_token"]
        self.founder = self.persona(self.token)

    def test_a_plain_request_is_answered_without_a_model_and_kept(self):
        for language, text, expected, reply in (
                ("en-IN", "Call me Ravi anna", {"user_name": "Ravi", "address": "anna"}, "Ravi anna"),
                ("en-IN", "From now on your name is Sakhi", {"assistant_name": "Sakhi"}, "I'm Sakhi"),
                ("te-IN", "నన్ను రవి అని పిలువు", {"user_name": "రవి", "address": "none"}, "రవి"),
                ("te-IN", "తక్కువగా మాట్లాడు", {"reply_length": "short"}, "తక్కువగా"),
                ("ta-IN", "என்னை ரவின்னு கூப்பிடுங்க", {"user_name": "ரவி", "address": "none"}, "ரவி"),
                ("ta-IN", "மரியாதையா பேசுங்க", {"formality": "polite"}, "மரியாதையா")):
            with self.subTest(text=text):
                done = self.turn(self.token, text, language)
                self.assertIn(reply, done["reply_text"])
                stored = memory.preferences(self.founder)
                self.assertEqual({key: stored[key] for key in expected}, expected)
                self.assertEqual(set(done["preferences_changed"]) >= set(expected), True)
        self.agent.assert_not_called()

    def test_a_mixed_message_is_answered_with_the_new_preference_at_once(self):
        self.agent.side_effect = lambda payload: answer(
            "Okay, sir. Buy only what sells in two days, sir. It keeps your cash free. Check the stock each night.")
        done = self.turn(self.token, "Don't call me sir, and talk shorter. What should I buy today?")
        self.assertNotIn("sir", done["reply_text"].casefold())
        body = done["reply_text"].partition("business partner. ")[2]
        self.assertLessEqual(live.count_sentences(body), 2, body)
        prompt = prompt_of(self.agent.call_args.args[0])
        self.assertIn("never more than 2", prompt)
        self.assertIn("Do not call update_preferences for it", prompt)
        self.turn(self.token, "What next?")
        self.assertIn("never more than 2", prompt_of(self.agent.call_args.args[0]))
        self.assertNotIn("Do not call update_preferences for it", prompt_of(self.agent.call_args.args[0]))

    def test_the_tool_changes_the_reply_that_called_it(self):
        store.save_turn_with_entries(self.founder, "test", "", "text", {"sold": [], "spent": [], "owed_to_me": [], "dues_paid": []})
        model = Scripted(call("update_preferences", {"address_custom": "captain", "assistant_name": "Sakhi"}),
                         answer("Done, captain. Saakh will use that from now on."))
        text = "It would feel lovely if captain was the word you picked for me, and Sakhi for you"
        reply, _, _, extras = agent.run(self.founder, {"conversation_history": []}, text, "en-IN", client=model)
        self.assertEqual(reply, "Done, captain. Sakhi will use that from now on.")
        self.assertIn('"captain"', prompt_of(model.requests[1]))
        self.assertIn("Your name in this call is Sakhi", prompt_of(model.requests[1]))
        self.assertEqual(extras["preferences_changed"], ["address", "address_custom", "assistant_name"])
        self.assertEqual(memory.preferences(self.founder)["address_custom"], "captain")

    def test_the_tool_cannot_save_a_name_that_nobody_said(self):
        model = Scripted(call("update_preferences", {"user_name": "Kumar"}), answer("Buy less milk today."))
        agent.run(self.founder, {}, "What should I buy?", "en-IN", client=model)
        self.assertIsNone(memory.preferences(self.founder)["user_name"])

    def test_an_unclear_wish_gets_one_question_and_the_bare_answer_counts(self):
        asked = self.turn(self.token, "change your name")
        self.assertTrue(asked["reply_text"].endswith(preferences.ASK["assistant_name"]["en-IN"]))
        done = self.turn(self.token, "Sakhi", session_id=asked["session_id"])
        self.assertIn("I'm Sakhi", done["reply_text"])
        self.agent.assert_not_called()

    def test_saakh_says_it_is_an_ai_under_any_name(self):
        for language, rename, question in (
                ("en-IN", "your name is Sakhi now", "Are you a real person?"),
                ("te-IN", "నీ పేరు సఖి", "నువ్వు మనిషివా?"), ("ta-IN", "உன் பேரு சகி", "நீங்க மனுஷனா?")):
            session = self.turn(self.token, rename, language)["session_id"]
            reply = self.turn(self.token, question, language, session_id=session)["reply_text"]
            self.assertIn("AI", reply)
            self.assertIn(names.assistant(memory.preferences(self.founder), language), reply)

    def test_household_savings_are_never_advised_on(self):
        for language, question, other in (
                ("en-IN", "Should I put my family savings in gold or a fixed deposit?", "I used my family savings last year."),
                ("te-IN", "ఇంటి పొదుపు ఎక్కడ పెట్టాలి?", "నిన్నటి చీటీ పంపు"), ("ta-IN", "குடும்பச் சேமிப்பை எங்க போடணும்?", "வீட்டு சாப்பாடு எவ்வளவு?")):
            with self.subTest(language):
                self.assertIn(household.REPLY[language], self.turn(self.token, question, language)["reply_text"])
                self.assertFalse(household.asks(other))
        self.agent.assert_not_called()
        self.assertFalse(household.asks("I have family savings of 2 lakh, what shop can I start?"))  # A business question.
        self.assertTrue(household.mentioned("Put it in a Fixed Deposit."))  # The model may not say it either.

    def test_the_context_stays_inside_its_budget(self):
        for n in range(60):
            store.save_turn_with_entries(self.founder, "test", "x", "text", {
                "sold": [{"item": f"నెయ్యి దోశ ప్రత్యేకం {n}", "quantity": n + 1, "unit_price": 40 + n}],
                "spent": [{"item": f"బియ్యం బస్తా {n}", "quantity": 2, "unit": "kg", "amount": 100 + n}],
                "owed_to_me": [{"person": f"వెంకటేశ్వర రావు {n}", "amount": 500 + n}], "dues_paid": []})
        memory.remember(self.founder, [{"kind": "product", "name": f"ఇడ్లీ {n}", "cost": 10 + n, "price": 20 + n} for n in range(20)])
        long_talk = [{"role": role, "content": "ఈరోజు అమ్మకాలు తక్కువగా ఉన్నాయి. " * 20} for role in ("user", "assistant") * 20]
        model = Scripted(answer("కొంచెం తక్కువ కొనండి, డబ్బు మిగులుతుంది."))
        agent.run(self.founder, {"conversation_history": long_talk}, "ఏం చేయాలి", "te-IN", client=model)
        size = memory.tokens(json.dumps(model.requests[0]["input"], ensure_ascii=False))
        limit = context.RECORDS_BUDGET_TOKENS + context.HISTORY_BUDGET_TOKENS + memory.MEMORY_BUDGET_TOKENS
        self.assertLess(size, limit + 900, "the JSON around the messages is the only addition")
        self.assertIn("customers_who_owe_us", json.dumps(model.requests[0]["input"]))


class GreetingTests(PersonaCase):
    def greet(self, token, language="en-IN", **payload):
        return self.turn(token, "", language, opening="silence", **payload)

    def test_the_first_call_introduces_saakh_once_and_asks_the_name(self):
        for language, answer_text, name in (("en-IN", "Ravi", "Ravi"), ("te-IN", "నా పేరు రవి", "రవి"), ("ta-IN", "நான் ரவி", "ரவி")):
            with self.subTest(language=language):
                token = self.agree(language)["browser_token"]
                first = self.greet(token, language)
                self.assertEqual(first["reply_text"], greetings.FIRST[language].format(assistant=names.SAAKH[language]))
                named = self.turn(token, answer_text, language, session_id=first["session_id"])
                self.assertIn(name, named["reply_text"])
                self.assertNotIn(names.SAAKH[language], named["reply_text"])
                later = self.greet(token, language)  # A new session, such as the next day.
                self.assertIn(name, later["reply_text"])
                self.assertNotIn(names.SAAKH[language], later["reply_text"])
                self.assertFalse(later["chips"])
        self.agent.assert_not_called()

    def test_a_returning_owner_hears_at_most_one_useful_line(self):
        token = self.agree()["browser_token"]
        founder = self.persona(token)
        session = self.turn(token, "my name is Ravi")["session_id"]
        self.assertEqual(self.greet(token)["reply_text"], "Hello Ravi! Tell me, what's on your mind today?")
        session = self.turn(token, "I sell idli near the bus stand")["session_id"]
        memory.save_notes(founder, session, memory.call_messages(founder, session), language="en-IN", summary=["Ravi said hello."],
                          open_items=["Ask the landlord about the rent", "Call the milk supplier"])
        call_again = self.greet(token)
        self.assertEqual(call_again["reply_text"], "Hello Ravi! Still open from last time: Ask the landlord about the rent.")
        # The same session does not hear the same line twice.
        self.assertIn("milk supplier", self.greet(token, session_id=call_again["session_id"])["reply_text"])
        # An item in English is not read out in a Telugu call.
        self.assertEqual(self.greet(token, "te-IN")["reply_text"], "నమస్తే Ravi! చెప్పండి, ఈరోజు ఏం మాట్లాడదాం?")

    def test_an_overdue_payment_comes_first_with_the_recorded_amount(self):
        token = self.agree()["browser_token"]
        founder = self.persona(token)
        self.turn(token, "call me Ravi")
        store.save_turn_with_entries(founder, "test", "x", "text", {
            "sold": [], "spent": [], "owed_to_me": [{"person": "Kumar", "amount": 1500}], "dues_paid": []})
        later = context.today() + timedelta(days=10)
        with patch.object(context, "today", return_value=later):
            self.assertEqual(self.greet(token)["reply_text"], "Hello Ravi! Kumar still has ₹1,500 to pay you.")

    def test_speaking_first_skips_the_prepared_greeting(self):
        token = self.agree()["browser_token"]
        session = self.greet(token)["session_id"]
        said = self.turn(token, "What should I buy today?", opening="speech", session_id=session)["reply_text"]
        self.assertEqual(said.count("AI business partner"), 1)
        self.assertNotIn("your name?", said)
        again = self.turn(token, "What should I buy today?", opening="speech")["reply_text"]
        self.assertNotIn("Saakh", again, "a later call never introduces it again")

    def test_after_a_wipe_the_name_is_asked_and_understood(self):
        token = self.agree()["browser_token"]
        session = self.turn(token, "call me Ravi")["session_id"]
        self.turn(token, "delete everything", session_id=session)
        done = self.turn(token, "yes", session_id=session)
        self.assertEqual(done["reply_text"], erase.DONE["en-IN"])
        named = self.turn(token, "Meena", session_id=done["session_id"])
        self.assertIn("Nice to meet you, Meena", named["reply_text"])


RESTART = """
import json, sys
from pathlib import Path
sys.path[:0] = [{root!r}, {tests!r}]
from app import main, store
store.DB_PATH = Path({db!r})
from test_api import ApiHarness
from test_support import fake_clients
from test_agent import answer
seen = []
def model(payload):
    seen.append(payload["system_instruction"])
    return answer("Okay, sir. I am Saakh. Buy less milk today.")
main.app.state.mentor_clients = {{**fake_clients(), "brain": "agent", "agent": model}}
http = ApiHarness(main.app)
lifespan = main.app.router.lifespan_context(main.app)
http.loop.run_until_complete(lifespan.__aenter__())
token = {token!r} or http.post("/api/consent", json={{"channel": "browser", "consent": True, "language": "en-IN"}}).json()["browser_token"]
replies = []
for text, opening in {turns!r}:
    body = http.post("/api/converse/stream", json={{"browser_token": token, "language": "en-IN", "text": text, "opening": opening}}).text
    replies.append(json.loads(body.splitlines()[-1])["reply_text"])
http.loop.run_until_complete(lifespan.__aexit__(None, None, None))
print("RESULT" + json.dumps({{"token": token, "replies": replies, "prompts": seen}}))
"""


class RestartTests(unittest.TestCase):
    def server(self, db, token, turns):
        """A separate Python process with a fresh server, as after a restart."""
        code = RESTART.format(root=str(ROOT), tests=str(ROOT / "tests"), db=str(db), token=token, turns=turns)
        environment = {**os.environ, "PHONE_HASH_KEY": "restart-tests-key-" * 3, "PYTHONIOENCODING": "utf-8"}
        environment.pop("ALLOW_LIVE_TESTS", None)
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=environment, capture_output=True, encoding="utf-8", timeout=60)
        line = next((line for line in done.stdout.splitlines() if line.startswith("RESULT")), None)
        self.assertIsNotNone(line, done.stderr[-2000:])
        return json.loads(line[6:])

    def test_preferences_survive_a_server_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "restart.db"
            first = self.server(db, None, [("Call me Ravi anna", None), ("From now on your name is Sakhi", None), ("talk shorter", None)])
            second = self.server(db, first["token"], [("", "silence"), ("What should I buy?", None)])
            self.assertEqual(second["replies"][0], "Hello Ravi anna! Tell me, what's on your mind today?")
            self.assertNotIn("Saakh", second["replies"][1])
            self.assertNotIn("sir", second["replies"][1])
            self.assertIn('"Ravi anna"', second["prompts"][0])
            self.assertIn("Sakhi", second["prompts"][0])
            self.assertIn("never more than 2", second["prompts"][0])


if __name__ == "__main__":
    unittest.main()
