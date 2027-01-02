"""Build deterministic synthetic SQLite histories for the Step 1 bake-off."""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from app import chain, sample_business, secretbox, store
from app.sample_business import SEED_DATA as _SEED_DATA


AS_OF = "2026-12-21"
DEFAULT_SEED = sample_business.DEFAULT_SEED
def _insert_auxiliary_data(founder_id, data):
    with store._connect() as db:
        db.execute(
            "CREATE TABLE golden_entities (founder_id INTEGER NOT NULL, entity_type TEXT NOT NULL, "
            "name TEXT NOT NULL, PRIMARY KEY (founder_id, entity_type, name))"
        )
        db.execute(
            "CREATE TABLE golden_supplier_bills (founder_id INTEGER NOT NULL, bill_id TEXT NOT NULL, "
            "supplier TEXT NOT NULL, item TEXT NOT NULL, quantity REAL NOT NULL, unit TEXT NOT NULL, "
            "amount REAL NOT NULL, issued_on TEXT NOT NULL, due_on TEXT NOT NULL, "
            "payment_cadence_days INTEGER NOT NULL, PRIMARY KEY (founder_id, bill_id))"
        )
        entities = [(founder_id, "product", name) for name in data["products"]]
        entities += [(founder_id, "supplier", name) for name in data["suppliers"]]
        entities += [(founder_id, "customer", name) for name in data["customers"]]
        db.executemany("INSERT INTO golden_entities VALUES (?, ?, ?)", entities)
        db.executemany(
            "INSERT INTO golden_supplier_bills VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(founder_id, *bill) for bill in data["bills"]],
        )
        # Make DB rows deterministic too; these timestamps are not hash inputs.
        fixed = AS_OF + "T00:00:00+05:30"
        for table in ("founders", "turns", "entries", "open_threads"):
            db.execute(f"UPDATE {table} SET created_at = ?", (fixed,))
        threads = db.execute("SELECT id FROM open_threads ORDER BY due_on, id").fetchall()
        for index, row in enumerate(threads, start=1):
            db.execute("UPDATE open_threads SET id = ? WHERE id = ?",
                       (f"seed-{founder_id}-{index:04d}", row[0]))


def _seed_founder(db_path: Path, code: str, data: dict, seed: int):
    rng = random.Random(seed)
    with patch.object(store, "DB_PATH", db_path):
        store.init_db()
        founder_id = store.get_or_create_founder(data["slug"], data["display_name"], is_demo=True)
        for day_index in range(sample_business.DAYS):
            day = (date.fromisoformat(AS_OF) - timedelta(days=20 - day_index)).isoformat()
            facts = sample_business.day_facts(data, rng, day_index)
            transcript = f"Synthetic seed_demo business notes for founder {code}, day {day_index + 1}."
            turn_id = store.save_turn(founder_id, "seed_demo", transcript, "synthetic", facts)
            store.save_entries(founder_id, turn_id, facts, day, source="seed_demo")
        _insert_auxiliary_data(founder_id, data)
        entries = store.list_entries(founder_id)
        if not entries or not chain.verify_chain(entries):
            raise RuntimeError(f"Seeded founder {code} has an invalid or empty hash chain.")
        return founder_id


def build_seed_histories(output_dir: str | Path, *, seed: int = DEFAULT_SEED) -> dict[str, Path]:
    """Build the two fixed-date synthetic databases and return their paths."""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    result = {}
    for code, data in _SEED_DATA.items():
        path = target / f"founder_{code.lower()}.db"
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite existing synthetic history: {path}")
        _seed_founder(path, code, data, seed + sample_business.SEED_OFFSET[code])
        result[code] = path
    return result


def canonical_seed_bytes(db_path: str | Path) -> bytes:
    """Stable byte representation of seed data, excluding SQLite file metadata."""
    db = sqlite3.connect(str(db_path))
    db.row_factory = sqlite3.Row
    try:
        founder = dict(db.execute(
            "SELECT id, slug, display_name, language, is_demo FROM founders ORDER BY id LIMIT 1"
        ).fetchone())
        entry_fields = ("id", "founder_id", "turn_id", "entry_date", "entry_type", "item", "person",
                        "quantity", "unit", "unit_price", "amount", "source", "grade", "prev_hash", "hash")
        entries = [dict(zip(entry_fields, row)) for row in db.execute(
            "SELECT " + ", ".join(entry_fields) + " FROM entries ORDER BY id"
        )]
        turns = [[secretbox.unseal(row["founder_id"], row[key]) if key in ("transcript", "extraction") else row[key]
                  for key in row.keys()] for row in db.execute(
            "SELECT id, founder_id, channel, transcript, stt_mode, extraction, latency_ms "
            "FROM turns ORDER BY id"
        )]
        entities = [list(row) for row in db.execute(
            "SELECT entity_type, name FROM golden_entities ORDER BY entity_type, name"
        )]
        bills = [list(row) for row in db.execute(
            "SELECT bill_id, supplier, item, quantity, unit, amount, issued_on, due_on, payment_cadence_days "
            "FROM golden_supplier_bills ORDER BY bill_id"
        )]
        threads = [list(row) for row in db.execute(
            "SELECT id, founder_id, kind, entry_id, params_json, due_on, status "
            "FROM open_threads ORDER BY id"
        )]
        payload = {"founder": founder, "turns": turns, "entries": entries, "entities": entities,
                   "supplier_bills": bills, "open_threads": threads}
        return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="runs/seed_histories")
    args = parser.parse_args(argv)
    paths = build_seed_histories(args.output_dir)
    for founder, path in paths.items():
        print(f"Founder {founder}: synthetic history ready at {path}")


if __name__ == "__main__":
    main()
