import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import secretbox, store


class StoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_path = Path(temp.name) / "test.db"
        db_patch = patch.object(store, "DB_PATH", db_path)
        db_patch.start()
        self.addCleanup(db_patch.stop)
        store.init_db()
        self.founder_id = store.get_or_create_founder("demo-meena", "Meena", is_demo=True)
        self.facts = {
            "sold": [{"item": "meals", "quantity": 100, "unit_price": 60}],
            "spent": [{"item": "oil", "quantity": 10, "unit": "litre", "amount": 1500}],
            "owed_to_me": [{"person": "Customer", "amount": 300}],
        }
        self.turn_id = store.save_turn(
            self.founder_id, "browser", "இன்று 100 சாப்பாடு விற்றேன்", "codemix", self.facts
        )

    def test_save_and_read_entries(self):
        count = store.save_entries(
            self.founder_id, self.turn_id, self.facts, "2026-12-18", source="seed_demo"
        )
        self.assertEqual(count, 3)
        rows = store.list_entries(self.founder_id, "2026-12-18", "2026-12-18")
        self.assertEqual([row["entry_type"] for row in rows], ["sold", "spent", "owed_to_me"])
        self.assertEqual(rows[0]["unit_price"], 60)
        self.assertEqual(rows[1]["quantity"], 10)
        self.assertEqual(rows[1]["unit"], "litre")
        self.assertEqual(rows[2]["amount"], 300)
        self.assertEqual(rows[0]["source"], "seed_demo")
        self.assertEqual(store.list_entries(self.founder_id, end="2026-12-17"), [])
        with closing(sqlite3.connect(store.DB_PATH)) as db:
            saved = db.execute("SELECT extraction FROM turns WHERE id = ?", (self.turn_id,)).fetchone()
        self.assertEqual(json.loads(secretbox.unseal(self.founder_id, saved[0])), self.facts)

    def test_original_schema_keeps_missing_values_unknown(self):
        facts = {
            "sold": [],
            "spent": [{"item": "rice", "amount": 200}],
            "owed_to_me": [],
        }
        store.save_entries(self.founder_id, self.turn_id, facts, "2026-12-19")
        row = store.list_entries(self.founder_id)[0]
        self.assertIsNone(row["quantity"])
        self.assertIsNone(row["unit"])

    def test_failed_save_rolls_back_entries(self):
        facts = {
            "sold": [{"item": "tea", "quantity": 2, "unit_price": 10}, {}],
            "spent": [],
            "owed_to_me": [],
        }
        with self.assertRaises(KeyError):
            store.save_entries(self.founder_id, self.turn_id, facts, "2026-12-18")
        self.assertEqual(store.list_entries(self.founder_id), [])

    def test_dues_paid_is_a_new_append_only_entry(self):
        facts = {"sold": [], "spent": [], "owed_to_me": [],
                 "dues_paid": [{"person": "Customer", "amount": 75}]}
        count = store.save_entries(self.founder_id, self.turn_id, facts, "2026-12-19")
        self.assertEqual(count, 1)
        row = store.list_entries(self.founder_id)[0]
        self.assertEqual((row["entry_type"], row["person"], row["amount"]),
                         ("dues_paid", "Customer", 75))
        self.assertIsNotNone(row["hash"])

    def test_date_range_and_turn_association(self):
        other = store.get_or_create_founder("demo-other", "Other", is_demo=True)
        with self.assertRaises(ValueError):
            store.save_entries(other, self.turn_id, self.facts, "2026-12-18")
        with self.assertRaises(ValueError):
            store.list_entries(self.founder_id, "2026-12-19", "2026-12-18")


if __name__ == "__main__":
    unittest.main()
