"""The prototype identity: one persona per browser, one consent line, and a complete wipe."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock, patch

from app import config, erase, i18n, main, store
from test_agent import answer
from test_api import ApiHarness
from test_support import fake_clients

FACTS = {"sold": [{"item": "tea", "quantity": 3, "unit_price": 10}], "spent": [],
         "owed_to_me": [{"person": "Kumar", "amount": 500}], "dues_paid": []}


class PersonaCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (patch.object(store, "DB_PATH", Path(temp.name) / "persona.db"),
                        patch.object(config, "PHONE_PIN_LOGIN", False),
                        patch.dict(os.environ, {"PHONE_HASH_KEY": "persona-tests-key-" * 3})):
            patcher.start()
            self.addCleanup(patcher.stop)
        store.init_db()
        self.agent = Mock(side_effect=lambda payload: answer("Keep the stock small this week."))
        previous = main.app.state.mentor_clients
        main.app.state.mentor_clients = {**fake_clients(), "brain": "agent", "agent": self.agent}
        self.addCleanup(setattr, main.app.state, "mentor_clients", previous)
        self.http = ApiHarness(main.app)
        self.addCleanup(self.http.loop.close)

    def agree(self, language="en-IN", **payload):
        return self.http.post("/api/consent", json={
            "channel": "browser", "consent": True, "language": language, **payload}).json()

    def persona(self, token):
        return main._existing_founder("browser", browser_token=token)["id"]

    def turn(self, token, text="", language="en-IN", **payload):
        response = self.http.post("/api/converse/stream", json={
            "browser_token": token, "language": language, "text": text, **payload})
        self.assertEqual(response.status_code, 200, response.text)
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[-1]["type"], "done", events[-1])
        return events[-1]

    def rows(self, founder_id):
        """How many rows each table holds for one persona, whatever tables there are."""
        with closing(store._connect()) as db:
            tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            return {table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE founder_id = ?", (founder_id,)).fetchone()[0]
                    for table in tables
                    if "founder_id" in {row[1] for row in db.execute(f"PRAGMA table_info({table})")}}


class PersonaTests(PersonaCase):
    def test_the_consent_text_matches_the_privacy_document(self):
        root = Path(main.__file__).resolve().parent.parent
        shown = json.loads((root / "web" / "i18n.json").read_text(encoding="utf-8"))
        for language in ("ta-IN", "te-IN", "en-IN"):
            self.assertEqual(shown[language]["consent"], i18n.STRINGS[language]["consent"])
        document = (root / "docs" / "privacy_terms_check.md").read_text(encoding="utf-8")
        self.assertIn("> " + shown["en-IN"]["consent"], document)

    def test_nothing_is_stored_before_consent(self):
        for path, payload in (("/api/consent", {"channel": "browser", "consent": False}),
                              ("/api/converse/stream", {"text": "hello", "browser_token": "x" * 40})):
            self.http.post(path, json=payload)
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)

    def test_phone_and_pin_login_are_off(self):
        token = self.agree()["browser_token"]
        for path, payload in (
                ("/api/pin", {"browser_token": token, "pin": "4812"}),
                ("/api/turn_text", {"transcript": "hi", "caller_number": "9876543210"}),
                ("/api/consent", {"channel": "caller", "caller_number": "9876543210", "consent": True})):
            self.assertEqual(self.http.post(path, json=payload).status_code, 404, path)

    def test_card_sharing_needs_no_pin_in_the_prototype(self):
        profile = self.agree()
        shared = self.http.post("/api/card/share", json={"browser_token": profile["browser_token"], "shared": True})
        self.assertEqual(shared.status_code, 200, shared.text)

    def test_deleting_wipes_every_table_and_starts_a_new_persona(self):
        profile = self.agree()
        token, other = profile["browser_token"], self.agree()["browser_token"]
        old, neighbour = self.persona(token), self.persona(other)
        for founder in (old, neighbour):
            store.save_turn_with_entries(founder, "test", "tea", "text", FACTS)
        self.turn(token, "My name is Ravi. What should I do today?")
        before = self.rows(neighbour)
        reply = self.http.post("/api/delete-my-data", json={"browser_token": token}).json()
        self.assertTrue(reply["ok"])
        self.assertNotEqual(reply["slug"], profile["slug"])
        self.assertEqual(set(self.rows(old).values()), {0})
        self.assertIsNone(store.get_founder(old))
        new = self.persona(token)
        self.assertNotEqual(new, old)
        self.assertEqual(set(self.rows(new).values()), {0})
        self.assertEqual(self.rows(neighbour), before, "another persona is untouched")

    def test_deleted_words_are_gone_from_the_database_file(self):
        token = self.agree()["browser_token"]
        store.save_turn_with_entries(self.persona(token), "test", "tea", "text", FACTS)
        self.assertIn(b"Kumar", store.DB_PATH.read_bytes())
        self.http.post("/api/delete-my-data", json={"browser_token": token})
        self.assertNotIn(b"Kumar", store.DB_PATH.read_bytes())

    def test_a_failed_wipe_changes_nothing(self):
        founder = self.persona(self.agree()["browser_token"])
        store.save_turn_with_entries(founder, "test", "tea", "text", FACTS)
        before = self.rows(founder)
        with patch.object(store, "PERSONAL_TABLES", ("open_threads", "no_such_table")), self.assertRaises(Exception):
            store.start_fresh(founder)
        self.assertEqual(self.rows(founder), before)
        self.assertIsNotNone(store.get_founder(founder)["browser_token_hash"])

    def test_deleting_by_voice_asks_first(self):
        for language, request, no, yes in (
                ("en-IN", "Please delete everything", "No, keep it", "Yes, delete"),
                ("te-IN", "నా డేటా అంతా డిలీట్ చేయండి", "వద్దు", "అవును, డిలీట్ చేయండి"),
                ("ta-IN", "எல்லாத்தையும் டெலிட் பண்ணுங்க", "வேண்டாம்", "ஆமா, டெலிட் பண்ணுங்க")):
            with self.subTest(language=language):
                token = self.agree(language)["browser_token"]
                founder = self.persona(token)
                store.save_turn_with_entries(founder, "test", "tea", "text", FACTS)
                asked = self.turn(token, request, language)
                self.assertIn(erase.ASK[language], asked["reply_text"])
                kept = self.turn(token, no, language, session_id=asked["session_id"])
                self.assertEqual(kept["reply_text"], erase.KEPT[language])
                self.assertTrue(store.list_entries(founder))
                # A yes that answers something else deletes nothing.
                self.turn(token, yes, language, session_id=asked["session_id"])
                self.assertTrue(store.list_entries(founder))
                self.turn(token, request, language, session_id=asked["session_id"])
                done = self.turn(token, yes, language, session_id=asked["session_id"])
                self.assertEqual(done["reply_text"], erase.DONE[language])
                self.assertTrue(done["persona_reset"])
                self.assertEqual(set(self.rows(founder).values()), {0})
                new = self.persona(token)
                self.assertIsNotNone(store.get_conversation_session(done["session_id"], new))

    def test_a_new_call_forgets_the_question_about_deleting(self):
        token = self.agree()["browser_token"]
        founder = self.persona(token)
        session = self.turn(token, "delete all my data")["session_id"]
        self.turn(token, "yes", session_id=session, opening="speech")
        self.assertIsNotNone(store.get_founder(founder))

    def test_what_counts_as_a_request_to_delete(self):
        for text in ("delete everything", "Delete my data and start fresh", "erase all my records please",
                     "forget everything about me", "can you wipe all of my data?", "Remove everything from your memory",
                     "నా సమాచారం మొత్తం తొలగించండి", "అన్నీ డిలీట్ చేసేయండి", "నా గురించి అంతా మర్చిపో", "నా data delete చేయి",
                     "என் தகவல் எல்லாத்தையும் நீக்குங்க", "எல்லாவற்றையும் அழிச்சிடுங்க", "என் data delete பண்ணு",
                     "என்னைப் பற்றி எல்லாம் மறந்துடுங்க"):
            self.assertTrue(erase.is_request(text), text)
        for text in ("delete the last entry", "don't delete everything", "Should I clear everything from the shelf?",
                     "I sold everything today", "clear all old stock", "నా డేటా డిలీట్ చేయవద్దు", "పాత స్టాక్ అన్నీ తీసేయాలా",
                     "எல்லாத்தையும் வித்துட்டேன்", "எதையும் டெலிட் பண்ண வேண்டாம்", "remove sugar from everything in the menu"):
            self.assertFalse(erase.is_request(text), text)

    def test_only_a_plain_yes_deletes(self):
        for text in ("yes", "Yes, delete.", "delete it", "yes please delete everything", "అవునండి", "ఎస్ డిలీట్", "ஆமாம்", "ஆமா, நீக்குங்க"):
            self.assertEqual(erase.answer(text), "yes", text)
        for text in ("no", "ok", "సరే", "சரி", "no, don't delete", "yes but no", "வேண்டாம்"):
            self.assertNotEqual(erase.answer(text), "yes", text)
        for text in ("yes but first tell me my sales", "how much does Kumar owe me?"):
            self.assertIsNone(erase.answer(text), text)


if __name__ == "__main__":
    unittest.main()
