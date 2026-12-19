"""Create four weeks of clearly labelled synthetic business records."""

import argparse
import json
from contextlib import closing
from datetime import date, datetime, timedelta

from app import chain, store

DEMO_SLUG = "demo-meena"


def seed_demo(as_of=None):
    """Seed once. Existing records for the demo founder are left unchanged."""
    if as_of is None:
        day = datetime.now(store.INDIA_TIME).date()
    elif isinstance(as_of, str):
        day = date.fromisoformat(as_of)
    else:
        day = as_of
    store.init_db()
    with closing(store._connect()) as db, db:
        founder = db.execute(
            "SELECT id, is_demo FROM founders WHERE slug = ?", (DEMO_SLUG,)
        ).fetchone()
        if founder is not None:
            if not founder["is_demo"]:
                raise ValueError("The demo slug is already used by a non-demo founder.")
            founder_id = founder["id"]
            existing = db.execute(
                "SELECT 1 FROM turns WHERE founder_id = ? "
                "UNION ALL SELECT 1 FROM entries WHERE founder_id = ? LIMIT 1",
                (founder_id, founder_id),
            ).fetchone()
            if existing is not None:
                return {"founder_id": founder_id, "created": False}
        else:
            cursor = db.execute(
                "INSERT INTO founders (slug, display_name, is_demo) VALUES (?, ?, 1)",
                (DEMO_SLUG, "Meena (synthetic demo)"),
            )
            founder_id = cursor.lastrowid
        previous_hash = chain.GENESIS

        for offset in range(27, -1, -1):
            business_date = (day - timedelta(days=offset)).isoformat()
            oil_cost = 1500 if offset < 7 else 1200
            has_dues = offset % 3 == 0
            facts = {
                "sold": [{"item": "meals", "quantity": 100, "unit_price": 60}],
                "spent": [
                    {"item": "oil", "quantity": 10, "unit": "litre", "amount": oil_cost},
                    {"item": "rice", "quantity": 40, "unit": "kg", "amount": 2000},
                ],
                "owed_to_me": [{"person": "Demo customer", "amount": 300}] if has_dues else [],
            }
            transcript = (
                f"இன்று 100 சாப்பாடு தலா 60 ரூபாய்க்கு விற்றேன். "
                f"10 லிட்டர் எண்ணெய் {oil_cost} ரூபாய்க்கும், 40 கிலோ அரிசி 2000 ரூபாய்க்கும் வாங்கினேன்."
            )
            if has_dues:
                transcript += " ஒரு வாடிக்கையாளர் 300 ரூபாய் தர வேண்டும்."
            cursor = db.execute(
                "INSERT INTO turns (founder_id, channel, transcript, stt_mode, extraction) "
                "VALUES (?, 'seed', ?, 'codemix', ?)",
                (founder_id, transcript, json.dumps(facts, ensure_ascii=False)),
            )
            turn_id = cursor.lastrowid
            rows = [
                (founder_id, turn_id, business_date, "sold", "meals", None, 100, None, 60, None),
                (founder_id, turn_id, business_date, "spent", "oil", None, 10, "litre", None, oil_cost),
                (founder_id, turn_id, business_date, "spent", "rice", None, 40, "kg", None, 2000),
            ]
            if has_dues:
                rows.append((founder_id, turn_id, business_date, "owed_to_me", None,
                             "Demo customer", None, None, None, 300))
            chained_rows = []
            for row in rows:
                entry = {
                    "founder_id": row[0], "entry_date": row[2], "entry_type": row[3],
                    "item": row[4], "person": row[5], "quantity": row[6], "unit": row[7],
                    "unit_price": row[8], "amount": row[9], "source": "seed_demo", "grade": "C",
                }
                digest = chain.entry_hash(previous_hash, entry)
                chained_rows.append((*row, "seed_demo", "C", previous_hash, digest))
                previous_hash = digest
            db.executemany(
                "INSERT INTO entries (founder_id, turn_id, entry_date, entry_type, item, person, "
                "quantity, unit, unit_price, amount, source, grade, prev_hash, hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                chained_rows,
            )
        return {"founder_id": founder_id, "created": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", help="Last business date in YYYY-MM-DD format")
    args = parser.parse_args()
    result = seed_demo(args.as_of)
    status = "created" if result["created"] else "already present"
    print(f"Synthetic demo data {status}. Founder ID: {result['founder_id']}")
