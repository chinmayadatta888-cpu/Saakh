"""One persona never sees another's data, and nothing personal or secret reaches the logs or the file in plain text."""

import json
import logging
import os
from unittest.mock import patch

from app import call_notes, main, memory, store
from test_agent import Scripted, answer, call
from test_persona import FACTS, PersonaCase

SECRETS = ("Zubeida", "Marigold", "Tirunelveli", "Quilting", "98431", "జుబేదా")


class IsolationTests(PersonaCase):
    def setUp(self):
        super().setUp()
        self.first, self.second = self.agree()["browser_token"], self.agree()["browser_token"]
        self.one, self.two = self.persona(self.first), self.persona(self.second)
        self.session = self.fill()

    def fill(self):
        """A persona with something in every kind of memory."""
        session = self.turn(self.first, "call me Zubeida, and what should I do today?")["session_id"]
        self.turn(self.first, "From now on your name is Marigold", session_id=session)
        self.turn(self.first, "My Quilting shop in Tirunelveli needs 98431 rupees", session_id=session)
        call_notes.write(self.one, session, Scripted(call("save_call_notes", {
            "summary": ["The Quilting shop in Tirunelveli needs 98431."], "open_items": ["Find 98431 for the Quilting shop"],
            "facts": [{"kind": "business_type", "text": "Quilting shop", "confidence": "clear"},
                      {"kind": "location", "text": "Tirunelveli", "confidence": "clear"}]})))
        self.turn(self.first, "నా పేరు జుబేదా, Quilting లో ఏం చేయాలి", "te-IN", session_id=session)
        return session

    def test_another_browser_never_receives_it(self):
        replies = [self.turn(self.second, "", opening="silence"), self.turn(self.second, "What do you know about me?"),
                   # Even with the other persona's session id.
                   self.turn(self.second, "What did I tell you?", session_id=self.session),
                   self.turn(self.second, "", opening="silence", session_id=self.session)]
        prompts = [request.args[0] for request in self.agent.call_args_list[-2:]]
        seen = json.dumps([replies, [{**prompt, "tools": None} for prompt in prompts]], ensure_ascii=False)
        for word in SECRETS:
            self.assertNotIn(word, seen)
        self.assertNotIn(self.session, [reply["session_id"] for reply in replies])
        self.assertEqual(memory.preferences(self.two), memory.DEFAULTS)
        own = json.dumps([memory.facts(self.two), memory.notes(self.two, 9)], ensure_ascii=False)
        for word in SECRETS:
            self.assertNotIn(word, own)
        self.assertEqual(memory.call_messages(self.two, self.session), [])

    def test_another_browser_cannot_change_or_delete_it(self):
        before = self.rows(self.one), memory.preferences(self.one), memory.facts(self.one)
        self.turn(self.second, "call me Kumar and talk shorter", session_id=self.session)
        self.http.post("/api/call/end", json={"browser_token": self.second, "session_id": self.session})
        memory.forget_words(self.two, self.session, 10 ** 6)
        memory.add_to_call(self.two, self.session, "en-IN", "hello", "hi")
        self.http.post("/api/delete-my-data", json={"browser_token": self.second})
        self.assertEqual((self.rows(self.one), memory.preferences(self.one), memory.facts(self.one)), before)

    def test_sealed_text_of_one_persona_cannot_be_read_as_another(self):
        with store.closing(store._connect()) as db, db:
            db.execute("UPDATE facts SET founder_id = ?", (self.two,))
        with self.assertRaises(Exception):
            memory.facts(self.two)

    def test_memory_is_not_readable_in_the_database_file(self):
        raw = store.DB_PATH.read_bytes()
        for path in store.DB_PATH.parent.glob(store.DB_PATH.name + "-*"):
            raw += path.read_bytes()
        for word in SECRETS:
            self.assertNotIn(word.encode(), raw, word)
            self.assertNotIn(json.dumps(word)[1:-1].encode(), raw, word)

    def test_logs_hold_no_personal_text_and_no_keys(self):
        fake_keys = {name: f"secret-value-of-{name}" for name in ("SARVAM_API_KEY", "GEMINI_API_KEY", "TAVILY_API_KEY")}
        with self.assertLogs(level=logging.DEBUG) as logs, patch.dict(os.environ, fake_keys):
            self.fill()
            main.app.state.mentor_clients["agent"] = Scripted(
                call("update_preferences", {"user_name": "Nobody"}), answer("Zubeida owes 777777 to Quilting."), answer("{bad: Quilting}"),
                answer("Zubeida, sell 777777."), *[answer("Quilting.")] * 9)
            self.turn(self.first, "Tell me about Quilting in Tirunelveli")
            store.save_turn_with_entries(self.one, "test", "Quilting", "text", FACTS)
            self.turn(self.first, "delete everything")
        text = "\n".join(logs.output)
        self.assertIn("Preferences changed: address, address_custom, user_name", text)
        for word in (*(word for word in SECRETS if word != "98431"), *fake_keys.values(), os.environ["PHONE_HASH_KEY"], self.first):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    import unittest
    unittest.main()
