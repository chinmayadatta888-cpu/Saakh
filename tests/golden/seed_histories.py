"""Build deterministic synthetic SQLite histories for the Step 1 bake-off."""

from __future__ import annotations

import argparse
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from app import chain, secretbox, store


AS_OF = "2026-12-21"
DEFAULT_SEED = 20261221
_SEED_DATA = {
    "A": {
        "slug": "seed-founder-a",
        "display_name": "Founder A - Synthetic Tiffin Kitchen",
        "products": ["Idli plate", "Dosa plate", "Lemon rice", "Special chutney", "Rice", "Oil", "Gas"],
        "suppliers": ["Anand Rice Traders", "Tamil Nadu Oil Depot", "Cauvery Wholesale", "Nallur Gas Depot"],
        "customers": ["Kavya Hostel Canteen", "Mullai Office Tiffin", "Anbu Events"],
        "sales": [("Idli plate", 24, 45), ("Dosa plate", 17, 55), ("Lemon rice", 12, 60)],
        "extra_sale": ("Special chutney", 10, 8),
        "cost_item": "Rice",
        "cost_supplier": "Anand Rice Traders",
        "cost_unit": "kg",
        "weekly_qty": 25,
        "weekly_costs": [48, 54, 60],
        "secondary_item": "Oil",
        "secondary_supplier": "Tamil Nadu Oil Depot",
        "secondary_unit": "litre",
        "secondary_qty": 8,
        "secondary_costs": [138, 143, 151],
        "debt_person": "Kavya Hostel Canteen",
        "debt_amounts": [450, 800, 1200],
        "paid_amount": 300,
        "dip_week": 2,
        "dip_factor": 0.76,
        "bills": [
            ("A-INV-01", "Anand Rice Traders", "Rice", 25, "kg", 1200, "2026-12-01", "2026-12-08", 7),
            ("A-INV-02", "Anand Rice Traders", "Rice", 25, "kg", 1350, "2026-12-08", "2026-12-15", 7),
            ("A-INV-03", "Tamil Nadu Oil Depot", "Oil", 8, "litre", 1208, "2026-12-15", "2026-12-22", 7),
        ],
    },
    "B": {
        "slug": "seed-founder-b",
        "display_name": "Founder B - Synthetic Andhra Tea Stall",
        "products": ["Masala tea cup", "Samosa", "Biscuit packet", "Tea powder", "Milk", "Sugar", "Cooking oil"],
        "suppliers": ["Ravi Tea Supply", "Srinivas Snack Wholesale", "Guntur Dairy"],
        "customers": ["Andhra Lodge Canteen", "Vijaya Office", "Sita Events"],
        "sales": [("Masala tea cup", 62, 15), ("Samosa", 26, 20), ("Biscuit packet", 22, 10)],
        "extra_sale": None,
        "cost_item": "Tea powder",
        "cost_supplier": "Ravi Tea Supply",
        "cost_unit": "kg",
        "weekly_qty": 5,
        "weekly_costs": [360, 395, 430],
        "secondary_item": "Milk",
        "secondary_supplier": "Guntur Dairy",
        "secondary_unit": "litre",
        "secondary_qty": 40,
        "secondary_costs": [50, 53, 57],
        "debt_person": "Andhra Lodge Canteen",
        "debt_amounts": [900, 1000, 1250],
        "paid_amount": 600,
        "dip_week": 1,
        "dip_factor": 0.82,
        "bills": [
            ("B-INV-01", "Ravi Tea Supply", "Tea powder", 5, "kg", 1800, "2026-12-01", "2026-12-08", 7),
            ("B-INV-02", "Ravi Tea Supply", "Tea powder", 5, "kg", 1975, "2026-12-08", "2026-12-15", 7),
            ("B-INV-03", "Guntur Dairy", "Milk", 40, "litre", 2280, "2026-12-15", "2026-12-22", 7),
        ],
    },
}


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
        for day_index in range(21):
            day = (date.fromisoformat(AS_OF) - timedelta(days=20 - day_index)).isoformat()
            week = day_index // 7
            dip = data["dip_factor"] if week == data["dip_week"] else 1.0
            facts = {"sold": [], "spent": [], "owed_to_me": [], "dues_paid": []}
            for item, base_qty, price in data["sales"]:
                quantity = max(1, round((base_qty + rng.randint(-3, 3)) * dip))
                facts["sold"].append({"item": item, "quantity": quantity, "unit_price": price})
            if data["extra_sale"] and day_index in (5, 12, 19):
                item, quantity, price = data["extra_sale"]
                facts["sold"].append({"item": item, "quantity": quantity + week, "unit_price": price})
            if day_index in (0, 7, 14):
                unit_cost = data["weekly_costs"][week]
                facts["spent"].append({
                    "item": data["cost_item"], "quantity": data["weekly_qty"], "unit": data["cost_unit"],
                    "amount": data["weekly_qty"] * unit_cost,
                })
                secondary_cost = data["secondary_costs"][week]
                facts["spent"].append({
                    "item": data["secondary_item"], "quantity": data["secondary_qty"],
                    "unit": data["secondary_unit"], "amount": data["secondary_qty"] * secondary_cost,
                })
            if day_index in (1, 8, 15):
                facts["owed_to_me"].append({
                    "person": data["debt_person"], "amount": data["debt_amounts"][day_index // 7],
                })
            if day_index == 10:
                facts["dues_paid"].append({"person": data["debt_person"], "amount": data["paid_amount"]})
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
        _seed_founder(path, code, data, seed + (0 if code == "A" else 10_009))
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
