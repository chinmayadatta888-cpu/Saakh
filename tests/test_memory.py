"""Preferences, facts and call notes: stored, encrypted, limited in size, and never shared between personas."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import memory, secretbox, store

SECRET = {"PHONE_HASH_KEY": "memory-tests-key-" * 3}


class MemoryCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (patch.object(store, "DB_PATH", Path(temp.name) / "memory.db"), patch.dict(os.environ, SECRET)):
            patcher.start()
            self.addCleanup(patcher.stop)
        store.init_db()
        self.me = store.get_or_create_founder("me", "New founder")
        self.other = store.get_or_create_founder("other", "New founder")

    def call(self, founder, *talk, language="en-IN", summary=("They talked about tea.",), open_items=(), facts=()):
        session = store.create_conversation_session(founder, language, "LISTEN", {})
        for said, reply in talk or (("How is tea selling?", "Well."),):
            memory.add_to_call(founder, session, language, said, reply)
        self.assertTrue(memory.save_notes(founder, session, memory.call_messages(founder, session), language=language,
                                          summary=list(summary), open_items=list(open_items), new_facts=facts))
        return session


class MemoryTests(MemoryCase):
    def test_preferences_have_defaults_and_are_kept(self):
        self.assertEqual(memory.preferences(self.me), memory.DEFAULTS)
        memory.save_preferences(self.me, {"user_name": "Ravi", "address": "anna"})
        memory.save_preferences(self.me, {"reply_length": "short"})
        self.assertEqual(memory.preferences(self.me), {**memory.DEFAULTS, "user_name": "Ravi", "address": "anna",
                                                       "reply_length": "short"})
        with self.assertRaises(sqlite3.IntegrityError):
            memory.save_preferences(self.me, {"address": "your majesty"})
        with self.assertRaises(ValueError):
            memory.save_preferences(self.me, {"founder_id": 2})

    def test_a_fact_is_updated_and_not_repeated(self):
        memory.remember(self.me, [{"kind": "location", "text": "Madurai"},
                                  {"kind": "product", "name": "tea", "cost": 6, "unit": "cup"},
                                  {"kind": "goal", "text": "open a second shop this year"}], said_on="2026-12-01")
        memory.remember(self.me, [{"kind": "location", "text": "Salem"}, {"kind": "product", "name": "Tea", "price": 12},
                                  {"kind": "goal", "text": "open a second shop next year"}], said_on="2026-12-20")
        kept = memory.facts(self.me)
        self.assertEqual(len(kept), 3)
        product = next(row for row in kept if row["kind"] == "product")
        self.assertEqual((product["cost"], product["price"]), (6, 12))
        self.assertEqual((product["source"], product["said_on"], product["confidence"]), ("user_said", "2026-12-20", "clear"))

    def test_a_guess_does_not_replace_what_was_said_plainly(self):
        memory.remember(self.me, [{"kind": "product", "name": "tea", "cost": 6}])
        memory.remember(self.me, [{"kind": "product", "name": "tea", "cost": 9, "confidence": "unsure"},
                                  {"kind": "product", "name": "coffee", "cost": 11, "confidence": "unsure"}])
        self.assertEqual({row["name"]: (row["cost"], row["confidence"]) for row in memory.facts(self.me)},
                         {"tea": (6, "clear"), "coffee": (11, "unsure")})

    def test_a_settled_debt_is_forgotten(self):
        memory.remember(self.me, [{"kind": "customer_due", "name": "Kumar", "amount": 500}])
        memory.remember(self.me, [{"kind": "customer_due", "name": "kumar", "settled": True}])
        self.assertEqual(memory.facts(self.me), [])

    def test_notes_replace_the_words_of_the_call(self):
        session = self.call(self.me, open_items=["Ask the supplier about sugar"])
        self.assertEqual(memory.call_messages(self.me, session), [])
        self.assertEqual(memory.open_items(self.me), ["Ask the supplier about sugar"])
        self.assertEqual(memory.days_active(self.me), 1)
        self.assertTrue(memory.has_met(self.me))
        self.assertFalse(memory.has_met(self.other))

    def test_one_persona_never_reads_or_changes_another(self):
        session = store.create_conversation_session(self.me, "en-IN", "LISTEN", {"secret": "Madurai"})
        memory.add_to_call(self.me, session, "en-IN", "I am from Madurai", "Good.")
        messages = memory.call_messages(self.me, session)
        # Another persona cannot write into this call, read it, or finish its notes, even with its id.
        memory.add_to_call(self.other, session, "en-IN", "intruder", "x")
        self.assertEqual(memory.call_messages(self.other, session), [])
        self.assertFalse(memory.save_notes(self.other, session, messages, language="en-IN", summary=["x"], open_items=[]))
        self.assertEqual(len(memory.call_messages(self.me, session)), 2)
        self.assertIsNone(store.get_conversation_session(session, self.other))
        self.assertFalse(store.update_conversation_session(session, self.other, "en-IN", "LISTEN", {}))
        memory.save_preferences(self.me, {"user_name": "Ravi"})
        memory.remember(self.me, [{"kind": "goal", "text": "second shop"}])
        memory.save_notes(self.me, session, messages, language="en-IN", summary=["From Madurai."], open_items=["Call Kumar"])
        self.assertEqual(memory.preferences(self.other), memory.DEFAULTS)
        self.assertEqual((memory.facts(self.other), memory.notes(self.other), memory.open_items(self.other),
                          memory.calls_without_notes(self.other)), ([], [], [], []))
        self.assertNotIn("Madurai", str(memory.for_prompt(self.other, "Madurai second shop")))

    def test_a_row_moved_to_another_persona_cannot_be_read(self):
        memory.remember(self.me, [{"kind": "goal", "text": "second shop"}])
        with closing(store._connect()) as db, db:
            db.execute("UPDATE facts SET founder_id = ?", (self.other,))
        with self.assertRaises(secretbox.Unreadable):
            memory.facts(self.other)

    def test_personal_text_is_encrypted_in_the_file(self):
        memory.save_preferences(self.me, {"user_name": "Ravindran", "assistant_name": "Sakhi"})
        memory.remember(self.me, [{"kind": "location", "text": "Tirunelveli"}])
        session = self.call(self.me, ("Kumaresan owes me", "Noted."), summary=["Kumaresan has not paid."],
                            open_items=["Ask Kumaresan"])
        memory.add_to_call(self.me, session, "en-IN", "Parthiban too", "Noted.")
        store.update_conversation_session(session, self.me, "en-IN", "LISTEN", {"conversation_history": ["Meenakshi"]})
        store.save_turn(self.me, "test", "Velmurugan bought tea", "text", {})
        content = store.DB_PATH.read_bytes()
        for word in (b"Ravindran", b"Sakhi", b"Tirunelveli", b"Kumaresan", b"Parthiban", b"Meenakshi", b"Velmurugan"):
            self.assertNotIn(word, content)
        self.assertEqual(store.get_conversation_session(session, self.me)["state"], {"conversation_history": ["Meenakshi"]})

    def test_encryption_needs_the_right_key_and_reads_older_rows(self):
        sealed = secretbox.seal(1, "Madurai")
        self.assertNotEqual(sealed, secretbox.seal(1, "Madurai"), "equal texts must not look equal")
        self.assertEqual(secretbox.unseal(1, "written before encryption"), "written before encryption")
        for environment in ({"PHONE_HASH_KEY": "another-key-" * 4}, {"PHONE_HASH_KEY": ""}):
            with patch.dict(os.environ, environment), self.assertRaises(secretbox.Unreadable):
                secretbox.unseal(1, sealed)
        with patch.dict(os.environ, {"PHONE_HASH_KEY": ""}):
            self.assertEqual(secretbox.seal(1, "plain"), "plain")

    def test_the_prompt_part_stays_inside_its_budget(self):
        long = "சரக்கு வாங்க கொஞ்சம் கூடுதல் பணம் தேவைப்படுகிறது " * 4
        memory.remember(self.me, [
            *({"kind": "product", "name": f"item{n} {long}", "cost": n, "price": n + 5} for n in range(20)),
            *({"kind": "goal", "text": f"{n} {n * 77} {long}"} for n in range(5)), {"kind": "location", "text": "Madurai"}])
        self.call(self.me, summary=[long, long], open_items=[f"{n} {long}" for n in range(5)])
        for budget in (100, 300, memory.MEMORY_BUDGET_TOKENS):
            self.assertLessEqual(memory._size(memory.for_prompt(self.me, "item7", budget=budget)), budget)

    def test_the_most_relevant_facts_come_first(self):
        memory.remember(self.me, [{"kind": "product", "name": name, "cost": 10} for name in ("coffee", "samosa", "biscuit")])
        memory.remember(self.me, [{"kind": "business_type", "text": "tea stall"}])
        told = memory.for_prompt(self.me, "should I raise the samosa price?")["owner_told_us"]
        self.assertEqual([row.get("name") or row["text"] for row in told][:2], ["samosa", "tea stall"])

    def test_recorded_dues_win_over_a_remembered_one(self):
        memory.remember(self.me, [{"kind": "customer_due", "name": "Kumar", "amount": 500}])
        self.assertIn("owner_told_us", memory.for_prompt(self.me))
        self.assertNotIn("owner_told_us", memory.for_prompt(self.me, recorded_people=["kumar"]))


if __name__ == "__main__":
    unittest.main()
