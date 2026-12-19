import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_DIR / "saakh.db"
SCHEMA_PATH = PROJECT_DIR / "schema.sql"
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))


def _connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db():
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.executescript(schema)


def get_or_create_founder(slug: str, display_name: str, *, is_demo: bool = False) -> int:
    """Return the database ID for a founder, creating the record if needed."""
    with closing(_connect()) as db, db:
        db.execute(
            "INSERT INTO founders (slug, display_name, is_demo) VALUES (?, ?, ?) "
            "ON CONFLICT(slug) DO NOTHING",
            (slug, display_name, int(is_demo)),
        )
        row = db.execute("SELECT id FROM founders WHERE slug = ?", (slug,)).fetchone()
        return row["id"]


def save_turn(
    founder_id: int,
    channel: str,
    transcript: str,
    mode: str,
    facts: dict,
    latency_ms: int | None = None,
) -> int:
    """Save a transcript and its extracted JSON, returning the turn ID."""
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "INSERT INTO turns (founder_id, channel, transcript, stt_mode, extraction, latency_ms) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (founder_id, channel, transcript, mode, json.dumps(facts, ensure_ascii=False), latency_ms),
        )
        return cursor.lastrowid


def _iso_date(value: str) -> str:
    return date.fromisoformat(value).isoformat()


def save_entries(
    founder_id: int,
    turn_id: int,
    facts: dict,
    entry_date: str | None = None,
    *,
    source: str = "self_reported",
) -> int:
    """Save individual facts as rows and return the number saved."""
    business_date = (
        _iso_date(entry_date) if entry_date is not None else datetime.now(INDIA_TIME).date().isoformat()
    )
    count = 0
    with closing(_connect()) as db, db:
        turn = db.execute(
            "SELECT id FROM turns WHERE id = ? AND founder_id = ?", (turn_id, founder_id)
        ).fetchone()
        if turn is None:
            raise ValueError("The turn does not belong to this founder.")
        for kind in ("sold", "spent", "owed_to_me"):
            items = facts[kind]
            if not isinstance(items, list):
                raise ValueError(f"{kind} must be a list.")
            for fact in items:
                item = fact["item"] if kind in ("sold", "spent") else None
                person = fact["person"] if kind == "owed_to_me" else None
                db.execute(
                    "INSERT INTO entries "
                    "(founder_id, turn_id, entry_date, entry_type, item, person, quantity, unit, "
                    "unit_price, amount, source, grade) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        founder_id, turn_id, business_date, kind, item, person,
                        fact.get("quantity") if kind != "owed_to_me" else None,
                        fact.get("unit") if kind == "spent" else None,
                        fact.get("unit_price") if kind == "sold" else None,
                        fact.get("amount") if kind != "sold" else None,
                        source, "C",
                    ),
                )
                count += 1
    return count


def list_entries(
    founder_id: int, start: str | None = None, end: str | None = None
) -> list[dict]:
    """Return entries in an inclusive YYYY-MM-DD date range."""
    start = _iso_date(start) if start is not None else None
    end = _iso_date(end) if end is not None else None
    if start is not None and end is not None and start > end:
        raise ValueError("start must be on or before end.")
    conditions = ["founder_id = ?"]
    values = [founder_id]
    if start is not None:
        conditions.append("entry_date >= ?")
        values.append(start)
    if end is not None:
        conditions.append("entry_date <= ?")
        values.append(end)
    query = "SELECT * FROM entries WHERE " + " AND ".join(conditions) + " ORDER BY entry_date, id"
    with closing(_connect()) as db:
        return [dict(row) for row in db.execute(query, values)]


def save_insight(
    founder_id: int, turn_id: int | None, basis: dict, text_ta: str, text_en: str
) -> int:
    """Save the selected action and its wording, returning the insight ID."""
    with closing(_connect()) as db, db:
        if turn_id is not None:
            turn = db.execute(
                "SELECT id FROM turns WHERE id = ? AND founder_id = ?", (turn_id, founder_id)
            ).fetchone()
            if turn is None:
                raise ValueError("The turn does not belong to this founder.")
        cursor = db.execute(
            "INSERT INTO insights (founder_id, turn_id, rule, basis_json, text_ta, text_en) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (founder_id, turn_id, basis["rule"], json.dumps(basis, ensure_ascii=False), text_ta, text_en),
        )
        return cursor.lastrowid


if __name__ == "__main__":
    init_db()
    print("Database created successfully.")
