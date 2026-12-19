import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import chain, identity, store


class IdentityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db_path = Path(temp.name) / "identity.db"
        db_patch = patch.object(store, "DB_PATH", self.db_path)
        db_patch.start()
        self.addCleanup(db_patch.stop)
        key_patch = patch.dict(os.environ, {"PHONE_HASH_KEY": "identity-tests-key-" * 3})
        key_patch.start()
        self.addCleanup(key_patch.stop)
        store.init_db()

    def test_phone_hash_normalizes_and_does_not_store_the_number(self):
        self.assertEqual(identity.phone_hash("98765 43210"), identity.phone_hash("+91 98765 43210"))
        self.assertNotIn("98765", identity.phone_hash("98765 43210"))

    def test_consent_is_required_before_profile_creation(self):
        token = identity.new_browser_token()
        with self.assertRaises(identity.ConsentRequired):
            identity.identify_or_create("browser", browser_token=token)
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)
        founder = identity.identify_or_create("browser", browser_token=token, consent=True)
        row = store.get_founder(founder["id"])
        self.assertIsNotNone(row["consent_at"])
        self.assertEqual(row["consent_version"], identity.CONSENT_VERSION)
        self.assertNotEqual(row["browser_token_hash"], token)

    def test_phone_consent_creates_and_recognizes_founder(self):
        founder = identity.identify_or_create("caller", caller_number="9876543210", consent=True)
        found_again = identity.identify_or_create("caller", caller_number="+91 9876543210")
        self.assertEqual(founder["id"], found_again["id"])

    def test_preferred_language_is_saved_and_can_change_without_a_pin(self):
        token = identity.new_browser_token()
        founder = identity.identify_or_create(
            "browser", browser_token=token, consent=True, language="te-IN"
        )
        self.assertEqual(founder["language"], "te-IN")
        updated = identity.identify_or_create("browser", browser_token=token, language="en-IN")
        self.assertEqual(updated["language"], "en-IN")
        self.assertEqual(store.get_founder(founder["id"])["language"], "en-IN")

    def test_pin_lockout_after_five_wrong_attempts(self):
        founder = identity.identify_or_create(
            "browser", browser_token=identity.new_browser_token(), consent=True
        )
        identity.set_pin(founder["id"], "4812")
        for _ in range(4):
            with self.assertRaises(identity.InvalidPin):
                identity.verify_pin(founder["id"], "0000")
        with self.assertRaises(identity.PinLocked):
            identity.verify_pin(founder["id"], "0000")
        with closing(store._connect()) as db:
            row = db.execute("SELECT pin_failed, pin_locked_until FROM founders WHERE id = ?",
                             (founder["id"],)).fetchone()
        self.assertEqual(row["pin_failed"], 5)
        self.assertIsNotNone(row["pin_locked_until"])
        with self.assertRaises(identity.PinLocked):
            identity.verify_pin(founder["id"], "4812")

    def test_saving_entries_creates_and_verifies_hash_chain(self):
        founder_id = store.get_or_create_founder("chain-test", "Synthetic", is_demo=True)
        facts = {"sold": [{"item": "tea", "quantity": 2, "unit_price": 10}],
                 "spent": [], "owed_to_me": []}
        turn_id, count = store.save_turn_with_entries(founder_id, "test", "synthetic", "text", facts)
        self.assertEqual(count, 1)
        rows = store.list_entries(founder_id)
        self.assertTrue(chain.verify_chain(rows))
        self.assertEqual(rows[0]["grade"], "C")
        self.assertEqual(rows[0]["prev_hash"], chain.GENESIS)

    def test_delete_founder_removes_all_related_rows_transactionally(self):
        founder_id = store.get_or_create_founder("delete-test", "Synthetic")
        facts = {"sold": [{"item": "tea", "quantity": 2, "unit_price": 10}],
                 "spent": [], "owed_to_me": []}
        turn_id, _count = store.save_turn_with_entries(founder_id, "test", "synthetic", "text", facts)
        store.save_insight(founder_id, turn_id, {"rule": "none"}, "பதிவுகளில் பெரிய மாற்றம் தெரியவில்லை.", "ta-IN")
        store.create_conversation_session(founder_id, "ta-IN", "LISTEN", {})
        store.create_open_thread(founder_id, "suggested_action", params={"suggestion": "record"})
        self.assertTrue(store.delete_founder(founder_id))
        with closing(store._connect()) as db:
            for table in ("founders", "turns", "entries", "insights", "conversation_sessions", "open_threads"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_migration_preserves_existing_demo_rows_and_backfills_chain(self):
        old_db = self.db_path.with_name("legacy.db")
        db_patch = patch.object(store, "DB_PATH", old_db)
        db_patch.start()
        self.addCleanup(db_patch.stop)
        with closing(sqlite3.connect(old_db)) as db:
            db.executescript("""
                CREATE TABLE founders (id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL,
                    display_name TEXT NOT NULL, language TEXT DEFAULT 'ta-IN',
                    is_demo INTEGER DEFAULT 0, created_at TEXT DEFAULT (datetime('now')));
                CREATE TABLE turns (id INTEGER PRIMARY KEY, founder_id INTEGER NOT NULL,
                    channel TEXT NOT NULL, transcript TEXT, stt_mode TEXT, extraction TEXT,
                    latency_ms INTEGER, created_at TEXT DEFAULT (datetime('now')));
                CREATE TABLE entries (id INTEGER PRIMARY KEY, founder_id INTEGER NOT NULL,
                    turn_id INTEGER, entry_date TEXT NOT NULL, entry_type TEXT NOT NULL,
                    item TEXT, person TEXT, quantity REAL, unit TEXT, unit_price REAL,
                    amount REAL, source TEXT DEFAULT 'self_reported', grade TEXT DEFAULT 'C',
                    created_at TEXT DEFAULT (datetime('now')));
                CREATE TABLE insights (id INTEGER PRIMARY KEY, founder_id INTEGER NOT NULL,
                    turn_id INTEGER, rule TEXT NOT NULL, basis_json TEXT NOT NULL,
                    text_ta TEXT, text_en TEXT, created_at TEXT DEFAULT (datetime('now')));
                INSERT INTO founders (slug, display_name, is_demo)
                    VALUES ('demo-legacy', 'Synthetic demo', 1);
                INSERT INTO turns (founder_id, channel, transcript, stt_mode, extraction)
                    VALUES (1, 'seed', 'synthetic', 'text', '{}');
                INSERT INTO entries (founder_id, turn_id, entry_date, entry_type,
                    item, quantity, unit_price, source, grade)
                    VALUES (1, 1, '2026-12-18', 'sold', 'tea', 2, 10, 'seed_demo', 'C');
                INSERT INTO entries (founder_id, turn_id, entry_date, entry_type,
                    person, amount, source, grade)
                    VALUES (1, 1, '2026-12-18', 'owed_to_me', 'Ravi', 300, 'seed_demo', 'C');
                INSERT INTO insights (founder_id, turn_id, rule, basis_json, text_ta, text_en)
                    VALUES (1, 1, 'none', '{"rule":"none"}', 'பழைய தமிழ் உரை', 'Old English text');
            """)
        store.init_db()
        self.assertEqual(store.get_founder_by_slug("demo-legacy")["is_demo"], 1)
        rows = store.list_entries(1)
        self.assertEqual(len(rows), 2)
        self.assertTrue(chain.verify_chain(rows))
        self.assertEqual(rows[0]["source"], "seed_demo")
        self.assertEqual(len(store.list_open_threads(1)), 1)
        with closing(store._connect()) as db:
            insight_row = db.execute("SELECT text, language FROM insights WHERE founder_id = 1").fetchone()
        self.assertEqual(tuple(insight_row), ("பழைய தமிழ் உரை", "ta-IN"))


if __name__ == "__main__":
    unittest.main()
