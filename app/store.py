import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app import chain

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
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(schema)
        db.execute("BEGIN IMMEDIATE")
        founder_columns = {row[1] for row in db.execute("PRAGMA table_info(founders)")}
        founder_additions = {
            "language": "TEXT NOT NULL DEFAULT 'ta-IN'",
            "phone_hash": "TEXT", "browser_token_hash": "TEXT", "pin_hash": "TEXT",
            "pin_failed": "INTEGER NOT NULL DEFAULT 0", "pin_locked_until": "TEXT",
            "consent_at": "TEXT", "consent_version": "TEXT",
            "share_card": "INTEGER NOT NULL DEFAULT 0", "deleted_at": "TEXT",
        }
        for name, definition in founder_additions.items():
            if name not in founder_columns:
                db.execute(f"ALTER TABLE founders ADD COLUMN {name} {definition}")
        insight_columns = {row[1] for row in db.execute("PRAGMA table_info(insights)")}
        if "text" not in insight_columns:
            db.execute("ALTER TABLE insights ADD COLUMN text TEXT")
        if "language" not in insight_columns:
            db.execute("ALTER TABLE insights ADD COLUMN language TEXT NOT NULL DEFAULT 'ta-IN'")
        if {"text_ta", "text_en"}.issubset(insight_columns):
            db.execute(
                "UPDATE insights SET text = COALESCE(text, text_ta, text_en, '') "
                "WHERE text IS NULL"
            )
        entry_columns = {row[1] for row in db.execute("PRAGMA table_info(entries)")}
        for name in ("prev_hash", "hash"):
            if name not in entry_columns:
                db.execute(f"ALTER TABLE entries ADD COLUMN {name} TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_founders_phone_hash ON founders(phone_hash) WHERE phone_hash IS NOT NULL")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_founders_browser_token_hash ON founders(browser_token_hash) WHERE browser_token_hash IS NOT NULL")
        for founder in db.execute("SELECT id FROM founders ORDER BY id").fetchall():
            rows = db.execute("SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder[0],)).fetchall()
            previous = chain.GENESIS
            for row in rows:
                entry = dict(row)
                if row["hash"] is None or row["prev_hash"] is None:
                    digest = chain.entry_hash(previous, entry)
                    db.execute("UPDATE entries SET prev_hash = ?, hash = ? WHERE id = ?", (previous, digest, row["id"]))
                    previous = digest
                else:
                    previous = row["hash"]
        db.commit()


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


def get_founder(founder_id: int):
    with closing(_connect()) as db:
        row = db.execute("SELECT * FROM founders WHERE id = ? AND deleted_at IS NULL", (founder_id,)).fetchone()
        return dict(row) if row is not None else None


def get_founder_by_slug(slug: str):
    with closing(_connect()) as db:
        row = db.execute("SELECT * FROM founders WHERE slug = ? AND deleted_at IS NULL", (slug,)).fetchone()
        return dict(row) if row is not None else None


def set_founder_language(founder_id: int, language: str) -> bool:
    """Update the preferred reply language; this action does not require a PIN."""
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE founders SET language = ? WHERE id = ? AND deleted_at IS NULL",
            (language, founder_id),
        )
        return cursor.rowcount == 1


def record_consent(founder_id: int, *, version="v1"):
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE founders SET consent_at = ?, consent_version = ? WHERE id = ? AND deleted_at IS NULL",
            (datetime.now(timezone.utc).isoformat(), version, founder_id),
        )
        return cursor.rowcount == 1


def save_pin(founder_id: int, pin_hash: str):
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE founders SET pin_hash = ?, pin_failed = 0, pin_locked_until = NULL "
            "WHERE id = ? AND deleted_at IS NULL",
            (pin_hash, founder_id),
        )
        return cursor.rowcount == 1


def register_pin_failure(founder_id: int, *, max_attempts: int, locked_until: str):
    with closing(_connect()) as db, db:
        db.execute(
            "UPDATE founders SET pin_failed = pin_failed + 1, "
            "pin_locked_until = CASE WHEN pin_failed + 1 >= ? THEN ? ELSE pin_locked_until END "
            "WHERE id = ? AND deleted_at IS NULL",
            (max_attempts, locked_until, founder_id),
        )


def reset_pin_failures(founder_id: int):
    with closing(_connect()) as db, db:
        db.execute("UPDATE founders SET pin_failed = 0, pin_locked_until = NULL WHERE id = ?", (founder_id,))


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
        return _insert_turn(db, founder_id, channel, transcript, mode, facts, latency_ms)


def _insert_turn(db, founder_id, channel, transcript, mode, facts, latency_ms):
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
        return _insert_entries(db, founder_id, turn_id, facts, business_date, source)


def _insert_entries(db, founder_id, turn_id, facts, business_date, source):
    turn = db.execute(
        "SELECT id FROM turns WHERE id = ? AND founder_id = ?", (turn_id, founder_id)
    ).fetchone()
    if turn is None:
        raise ValueError("The turn does not belong to this founder.")
    latest = db.execute(
        "SELECT hash FROM entries WHERE founder_id = ? ORDER BY id DESC LIMIT 1", (founder_id,)
    ).fetchone()
    previous = latest["hash"] if latest is not None and latest["hash"] else chain.GENESIS
    count = 0
    for kind in ("sold", "spent", "owed_to_me"):
        items = facts[kind]
        if not isinstance(items, list):
            raise ValueError(f"{kind} must be a list.")
        for fact in items:
            entry = {
                "founder_id": founder_id, "entry_date": business_date, "entry_type": kind,
                "item": fact["item"] if kind in ("sold", "spent") else None,
                "person": fact["person"] if kind == "owed_to_me" else None,
                "quantity": fact.get("quantity") if kind != "owed_to_me" else None,
                "unit": fact.get("unit") if kind == "spent" else None,
                "unit_price": fact.get("unit_price") if kind == "sold" else None,
                "amount": fact.get("amount") if kind != "sold" else None,
                "source": source, "grade": "C",
            }
            digest = chain.entry_hash(previous, entry)
            db.execute(
                "INSERT INTO entries "
                "(founder_id, turn_id, entry_date, entry_type, item, person, quantity, unit, "
                "unit_price, amount, source, grade, prev_hash, hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (founder_id, turn_id, entry["entry_date"], kind, entry["item"], entry["person"],
                 entry["quantity"], entry["unit"], entry["unit_price"], entry["amount"],
                 source, "C", previous, digest),
            )
            previous = digest
            count += 1
    return count


def save_turn_with_entries(founder_id, channel, transcript, mode, facts, latency_ms=None, *, source="self_reported"):
    """Atomically save one turn and its grade-C chained entries."""
    business_date = datetime.now(INDIA_TIME).date().isoformat()
    with closing(_connect()) as db, db:
        turn_id = _insert_turn(db, founder_id, channel, transcript, mode, facts, latency_ms)
        count = _insert_entries(db, founder_id, turn_id, facts, business_date, source)
        return turn_id, count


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
    founder_id: int, turn_id: int | None, basis: dict, text: str, language: str
) -> int:
    """Save one localized, deterministic action explanation."""
    with closing(_connect()) as db, db:
        if turn_id is not None:
            turn = db.execute(
                "SELECT id FROM turns WHERE id = ? AND founder_id = ?", (turn_id, founder_id)
            ).fetchone()
            if turn is None:
                raise ValueError("The turn does not belong to this founder.")
        cursor = db.execute(
            "INSERT INTO insights (founder_id, turn_id, rule, basis_json, text, language) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (founder_id, turn_id, basis["rule"], json.dumps(basis, ensure_ascii=False), text, language),
        )
        return cursor.lastrowid


def delete_founder(founder_id: int) -> bool:
    """Remove one founder and all related rows in one transaction."""
    with closing(_connect()) as db, db:
        exists = db.execute("SELECT id FROM founders WHERE id = ?", (founder_id,)).fetchone()
        if exists is None:
            return False
        db.execute("DELETE FROM entries WHERE founder_id = ?", (founder_id,))
        db.execute("DELETE FROM insights WHERE founder_id = ?", (founder_id,))
        db.execute("DELETE FROM turns WHERE founder_id = ?", (founder_id,))
        db.execute("DELETE FROM founders WHERE id = ?", (founder_id,))
        return True


def public_summary(slug: str):
    """Return opted-in totals only, excluding identity and entry-level details."""
    with closing(_connect()) as db:
        founder = db.execute(
            "SELECT id, share_card FROM founders WHERE slug = ? AND deleted_at IS NULL", (slug,)
        ).fetchone()
        if founder is None:
            return None
        if not founder["share_card"]:
            return {"shared": False}
        entries = [dict(row) for row in db.execute(
            "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder["id"],)
        )]
        sales = sum((row["quantity"] or 0) * (row["unit_price"] or 0)
                    for row in entries if row["entry_type"] == "sold")
        return {
            "shared": True,
            "record_count": len(entries),
            "business_days": len({row["entry_date"] for row in entries}),
            "sales_total": round(sales, 2),
            "chain_valid": chain.verify_chain(entries),
        }


if __name__ == "__main__":
    before = {}
    if DB_PATH.exists():
        with closing(_connect()) as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table in ("founders", "turns", "entries", "insights"):
                before[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] if table in tables else 0
    init_db()
    with closing(_connect()) as db:
        after = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("founders", "turns", "entries", "insights")
        }
        founder_ids = [row[0] for row in db.execute("SELECT id FROM founders")]
        valid_chains = 0
        for founder_id in founder_ids:
            rows = [dict(row) for row in db.execute(
                "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder_id,)
            )]
            if rows and not chain.verify_chain(rows):
                raise SystemExit("Database migration stopped because an entry hash chain needs review.")
            if rows:
                valid_chains += 1
    if before and before != after:
        raise SystemExit("Database migration changed existing row counts.")
    print(
        "Database migration complete. Existing row counts preserved: "
        f"founders={after['founders']}, turns={after['turns']}, "
        f"entries={after['entries']}, insights={after['insights']}. "
        f"Verified entry chains for {valid_chains} founder profiles."
    )
