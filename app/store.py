import json
import secrets
import uuid
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from pathlib import Path

from app import chain, secretbox

PROJECT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_DIR / "saakh.db"
SCHEMA_PATH = PROJECT_DIR / "schema.sql"
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
SAMPLE_SOURCE = "seed_demo"  # Entries of the synthetic sample business.


def _connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA secure_delete = ON")  # Deleted text is overwritten in the file, not just unlinked.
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
            verified = [dict(row) for row in db.execute(
                "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder[0],)
            ).fetchall()]
            if verified and not chain.verify_chain(verified):
                raise sqlite3.DatabaseError("Entry hash-chain verification failed during migration.")
            latest_turn = db.execute(
                "SELECT turn_id FROM entries WHERE founder_id = ? AND turn_id IS NOT NULL ORDER BY id DESC LIMIT 1",
                (founder[0],),
            ).fetchone()
            db.execute(
                "INSERT OR IGNORE INTO founder_undo_state (founder_id, available_turn_id) VALUES (?, ?)",
                (founder[0], latest_turn[0] if latest_turn else None),
            )
        debts = db.execute(
            "SELECT e.id, e.founder_id, e.entry_date, e.person FROM entries e "
            "LEFT JOIN open_threads o ON o.entry_id = e.id AND o.kind = 'unpaid_dues' "
            "WHERE e.entry_type = 'owed_to_me' AND e.amount IS NOT NULL AND o.id IS NULL"
        ).fetchall()
        for debt in debts:
            try:
                due_on = (date.fromisoformat(debt["entry_date"]) + timedelta(days=3)).isoformat()
            except (TypeError, ValueError):
                continue
            db.execute(
                "INSERT INTO open_threads (id, founder_id, kind, entry_id, params_json, due_on) "
                "VALUES (?, ?, 'unpaid_dues', ?, ?, ?)",
                (uuid.uuid4().hex, debt["founder_id"], debt["id"],
                 json.dumps({"person": debt["person"]}, ensure_ascii=False), due_on),
            )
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
        (founder_id, channel, secretbox.seal(founder_id, transcript), mode,
         secretbox.seal(founder_id, json.dumps(facts, ensure_ascii=False)), latency_ms),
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
    for kind in ("sold", "spent", "owed_to_me", "dues_paid"):
        items = facts.get(kind, [])
        if not isinstance(items, list):
            raise ValueError(f"{kind} must be a list.")
        for fact in items:
            entry = {
                "founder_id": founder_id, "entry_date": business_date, "entry_type": kind,
                "item": fact["item"] if kind in ("sold", "spent") else None,
                "person": fact["person"] if kind in ("owed_to_me", "dues_paid") else None,
                "quantity": fact.get("quantity") if kind in ("sold", "spent") else None,
                "unit": fact.get("unit") if kind == "spent" else None,
                "unit_price": fact.get("unit_price") if kind == "sold" else None,
                "amount": fact.get("amount") if kind != "sold" else None,
                "source": source, "grade": "C",
            }
            digest = chain.entry_hash(previous, entry)
            cursor = db.execute(
                "INSERT INTO entries "
                "(founder_id, turn_id, entry_date, entry_type, item, person, quantity, unit, "
                "unit_price, amount, source, grade, prev_hash, hash) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (founder_id, turn_id, entry["entry_date"], kind, entry["item"], entry["person"],
                 entry["quantity"], entry["unit"], entry["unit_price"], entry["amount"],
                 source, "C", previous, digest),
            )
            if kind == "owed_to_me" and entry["amount"] is not None:
                due_on = (date.fromisoformat(business_date) + timedelta(days=3)).isoformat()
                db.execute(
                    "INSERT INTO open_threads (id, founder_id, kind, entry_id, params_json, due_on) "
                    "VALUES (?, ?, 'unpaid_dues', ?, ?, ?)",
                    (uuid.uuid4().hex, founder_id, cursor.lastrowid,
                     json.dumps({"person": entry["person"]}, ensure_ascii=False), due_on),
                )
            previous = digest
            count += 1
    paid_people = {
        (fact.get("person") or "").strip().casefold()
        for fact in facts.get("dues_paid", [])
        if isinstance(fact, dict)
    }
    for person in paid_people:
        rows = db.execute(
            "SELECT entry_type, amount FROM entries WHERE founder_id = ? AND lower(COALESCE(person, '')) = ?",
            (founder_id, person),
        ).fetchall()
        owed = sum(row["amount"] or 0 for row in rows if row["entry_type"] == "owed_to_me")
        paid = sum(row["amount"] or 0 for row in rows if row["entry_type"] == "dues_paid")
        if paid >= owed:
            threads = db.execute(
                "SELECT id, params_json FROM open_threads WHERE founder_id = ? "
                "AND kind = 'unpaid_dues' AND status = 'open'", (founder_id,)
            ).fetchall()
            for thread in threads:
                try:
                    thread_person = (json.loads(thread["params_json"]).get("person") or "").strip().casefold()
                except (AttributeError, TypeError, ValueError):
                    continue
                if thread_person == person:
                    db.execute("UPDATE open_threads SET status = 'closed' WHERE id = ?", (thread["id"],))
    if count:
        db.execute(
            "INSERT INTO founder_undo_state (founder_id, available_turn_id, last_undone_turn_id) "
            "VALUES (?, ?, NULL) ON CONFLICT(founder_id) DO UPDATE SET "
            "available_turn_id = excluded.available_turn_id, last_undone_turn_id = NULL",
            (founder_id, turn_id),
        )
    return count


def save_turn_with_entries(founder_id, channel, transcript, mode, facts, latency_ms=None, *, source="self_reported"):
    """Atomically save one turn and its grade-C chained entries."""
    business_date = datetime.now(INDIA_TIME).date().isoformat()
    with closing(_connect()) as db, db:
        turn_id = _insert_turn(db, founder_id, channel, transcript, mode, facts, latency_ms)
        count = _insert_entries(db, founder_id, turn_id, facts, business_date, source)
        return turn_id, count


def save_sample_history(founder_id, history):
    """Save [(date, facts)] of the synthetic shop in one transaction. False if the persona has records already."""
    with closing(_connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("SELECT 1 FROM entries WHERE founder_id = ? LIMIT 1", (founder_id,)).fetchone():
                db.rollback()
                return False
            for day, facts in history:
                turn_id = _insert_turn(db, founder_id, SAMPLE_SOURCE, f"Synthetic sample business, {day}.", "synthetic", facts, None)
                _insert_entries(db, founder_id, turn_id, facts, day, SAMPLE_SOURCE)
            db.execute("UPDATE founders SET is_demo = 1 WHERE id = ?", (founder_id,))
            db.commit()
            return True
        except BaseException:
            db.rollback()
            raise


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


def record_product_cost(founder_id: int, product: str, unit: str, unit_cost: float, *, source="self_reported", source_entry_id=None):
    """Append a product's explicitly recorded cost per selling unit."""
    product = (product or "").strip()
    unit = (unit or "").strip()
    try:
        value = float(unit_cost)
    except (TypeError, ValueError):
        value = float("nan")
    if not product or not unit or isinstance(unit_cost, bool) or not isfinite(value) or value < 0:
        raise ValueError("Product, unit, and a non-negative recorded unit cost are required.")
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "INSERT INTO product_costs (founder_id, product, unit, unit_cost, source, source_entry_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (founder_id, product, unit, value, source, source_entry_id),
        )
        return cursor.lastrowid


def latest_product_cost(founder_id: int, product: str):
    """Return the latest stored product cost; never derive or guess one."""
    folded = (product or "").strip().casefold()
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT * FROM product_costs WHERE founder_id = ? ORDER BY recorded_at DESC, id DESC",
            (founder_id,),
        ).fetchall()
    return next((dict(row) for row in rows if row["product"].strip().casefold() == folded), None)


def record_cash_position(founder_id: int, amount: float, *, source="self_reported"):
    """Append an explicitly recorded current business cash position."""
    try:
        value = float(amount)
    except (TypeError, ValueError):
        value = float("nan")
    if isinstance(amount, bool) or not isfinite(value) or value < 0:
        raise ValueError("Cash position must be a non-negative number.")
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "INSERT INTO business_cash_positions (founder_id, amount, source) VALUES (?, ?, ?)",
            (founder_id, value, source),
        )
        return cursor.lastrowid


def latest_cash_position(founder_id: int):
    with closing(_connect()) as db:
        row = db.execute(
            "SELECT * FROM business_cash_positions WHERE founder_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1",
            (founder_id,),
        ).fetchone()
        return dict(row) if row is not None else None


def add_business_commitment(founder_id: int, kind: str, amount: float, *, due_on=None, party=None, description=None):
    if kind not in {"expected_cash_in", "expected_cash_out", "supplier_due", "pending_order"}:
        raise ValueError("Unknown business commitment type.")
    try:
        value = float(amount)
    except (TypeError, ValueError):
        value = float("nan")
    if isinstance(amount, bool) or not isfinite(value) or value < 0:
        raise ValueError("Commitment amount must be a non-negative number.")
    if due_on is not None:
        due_on = _iso_date(due_on)
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "INSERT INTO business_commitments (founder_id, kind, amount, party, description, due_on) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (founder_id, kind, value, (party or "").strip() or None,
             (description or "").strip() or None, due_on),
        )
        return cursor.lastrowid


def list_business_commitments(founder_id: int, *, open_only=True):
    query = "SELECT * FROM business_commitments WHERE founder_id = ?"
    values = [founder_id]
    if open_only:
        query += " AND status = 'open'"
    query += " ORDER BY due_on, id"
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


def save_price_facts(item, region, unit, found_by, facts):
    with closing(_connect()) as db, db:
        db.executemany(
            "INSERT INTO price_facts (item, region, unit, low, high, as_of, source_url, found_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(item, region, unit, f["low"], f["high"], f["as_of"], f["source_url"], found_by) for f in facts])


def latest_price_facts(item, region, unit, since):
    """The facts of the most recent lookup, or an empty list if it was before `since`."""
    key = (item, region, unit)
    with closing(_connect()) as db:
        return [dict(row) for row in db.execute(
            "SELECT low, high, as_of, source_url, found_by FROM price_facts "
            "WHERE item = ? AND region = ? AND unit = ? AND as_of >= ? AND as_of = "
            "(SELECT MAX(as_of) FROM price_facts WHERE item = ? AND region = ? AND unit = ?) ORDER BY id",
            (*key, since, *key))]


def claim_price_search(visitor, item, *, per_day, per_month):
    """Count one paid search, unless this visitor or the month has used up its share."""
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        day = db.execute("SELECT COUNT(*) FROM price_searches WHERE visitor = ? AND searched_at > "
                         "datetime('now', '-1 day')", (visitor,)).fetchone()[0]
        month = db.execute("SELECT COUNT(*) FROM price_searches WHERE searched_at >= "
                           "datetime('now', 'start of month')").fetchone()[0]
        if day >= per_day or month >= per_month:
            return False
        db.execute("INSERT INTO price_searches (visitor, item) VALUES (?, ?)", (visitor, item))
        return True


def delete_founder(founder_id: int) -> bool:
    """Remove one founder and all related rows in one transaction."""
    with closing(_connect()) as db, db:
        exists = db.execute("SELECT id FROM founders WHERE id = ?", (founder_id,)).fetchone()
        if exists is None:
            return False
        _wipe(db, founder_id)
        return True


# Rows that point to others come first.
PERSONAL_TABLES = ("messages", "cards", "business_cards", "call_messages", "call_notes", "facts", "preferences", "active_days", "open_threads", "conversation_sessions", "entries", "insights", "business_commitments",
                   "founder_undo_state", "business_cash_positions", "product_costs", "turns")


def _wipe(db, founder_id):
    # The credit still counts for the month, but no longer points to this person.
    db.execute("UPDATE price_searches SET visitor = 0, item = '' WHERE visitor = ?", (founder_id,))
    for table in PERSONAL_TABLES:
        db.execute(f"DELETE FROM {table} WHERE founder_id = ?", (founder_id,))
    db.execute("DELETE FROM founders WHERE id = ?", (founder_id,))


def start_fresh(founder_id: int):
    """Wipe a persona and start an empty one for the same browser, in one transaction. Returns the new row.

    Only the browser id, the language and the consent carry over. The new row is added before the old one
    goes, so that its id is never the old id and late work for the old persona cannot reach it.
    """
    with closing(_connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = db.execute("SELECT * FROM founders WHERE id = ? AND deleted_at IS NULL", (founder_id,)).fetchone()
        if old is None:
            return None
        db.execute("UPDATE founders SET browser_token_hash = NULL, phone_hash = NULL WHERE id = ?", (founder_id,))
        new_id = db.execute(
            "INSERT INTO founders (slug, display_name, language, browser_token_hash, phone_hash, consent_at, "
            "consent_version) VALUES (?, 'New founder', ?, ?, ?, ?, ?)",
            (secrets.token_urlsafe(12), old["language"], old["browser_token_hash"], old["phone_hash"],
             old["consent_at"], old["consent_version"])).lastrowid
        _wipe(db, founder_id)
        return dict(db.execute("SELECT * FROM founders WHERE id = ?", (new_id,)).fetchone())


def undo_last_confirmed_turn(founder_id: int):
    """Undo only the latest eligible confirmed turn, once, in one transaction."""
    with closing(_connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            state = db.execute(
                "SELECT available_turn_id FROM founder_undo_state WHERE founder_id = ?",
                (founder_id,),
            ).fetchone()
            if state is None or state["available_turn_id"] is None:
                db.commit()
                return None
            turn_id = state["available_turn_id"]
            latest_entry = db.execute(
                "SELECT turn_id FROM entries WHERE founder_id = ? ORDER BY id DESC LIMIT 1",
                (founder_id,),
            ).fetchone()
            if latest_entry is None or latest_entry["turn_id"] != turn_id:
                raise sqlite3.DatabaseError("Undo is not the latest founder entry.")
            rows_before = [dict(row) for row in db.execute(
                "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder_id,)
            ).fetchall()]
            if rows_before and not chain.verify_chain(rows_before):
                raise sqlite3.DatabaseError("The founder hash chain is already broken.")
            count = db.execute(
                "SELECT COUNT(*) FROM entries WHERE founder_id = ? AND turn_id = ?",
                (founder_id, turn_id),
            ).fetchone()[0]
            if not count:
                db.execute(
                    "UPDATE founder_undo_state SET available_turn_id = NULL, last_undone_turn_id = ? "
                    "WHERE founder_id = ?", (turn_id, founder_id),
                )
                db.commit()
                return None
            db.execute(
                "DELETE FROM open_threads WHERE founder_id = ? AND entry_id IN "
                "(SELECT id FROM entries WHERE founder_id = ? AND turn_id = ?)",
                (founder_id, founder_id, turn_id),
            )
            db.execute("DELETE FROM insights WHERE founder_id = ? AND turn_id = ?", (founder_id, turn_id))
            db.execute("DELETE FROM entries WHERE founder_id = ? AND turn_id = ?", (founder_id, turn_id))
            db.execute("DELETE FROM turns WHERE founder_id = ? AND id = ?", (founder_id, turn_id))
            db.execute(
                "UPDATE founder_undo_state SET available_turn_id = NULL, last_undone_turn_id = ? "
                "WHERE founder_id = ?", (turn_id, founder_id),
            )
            sessions = db.execute(
                "SELECT id, state_json FROM conversation_sessions WHERE founder_id = ?", (founder_id,)
            ).fetchall()
            for session in sessions:
                try:
                    session_state = json.loads(secretbox.unseal(founder_id, session["state_json"]))
                except (TypeError, ValueError, secretbox.Unreadable):
                    continue
                if session_state.get("turn_id") != turn_id:
                    continue
                for key, value in (("turn_id", None), ("basis", {}), ("reply_basis", {}),
                                   ("insight_text", None), ("sales_basis", {}),
                                   ("pending_facts", None), ("pending_transcript", None),
                                   ("pending_slot", None), ("pending_outlier", None),
                                   ("followup_count", 0)):
                    session_state[key] = value
                db.execute(
                    "UPDATE conversation_sessions SET stage = 'LISTEN', state_json = ? WHERE id = ?",
                    (_sealed_state(founder_id, session_state), session["id"]),
                )
            remaining = [dict(row) for row in db.execute(
                "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder_id,)
            ).fetchall()]
            if remaining and not chain.verify_chain(remaining):
                raise sqlite3.DatabaseError("Undo did not preserve the founder hash chain.")
            db.commit()
            return {"undone": True, "turn_id": turn_id, "entry_count": count,
                    "chain_valid": True, "remaining_entries": len(remaining)}
        except Exception:
            db.rollback()
            raise


def _sealed_state(founder_id, state):
    """The state holds the last words of the conversation, so it is encrypted."""
    return secretbox.seal(founder_id, json.dumps(state, ensure_ascii=False))


def create_conversation_session(founder_id: int, language: str, stage: str, state: dict) -> str:
    session_id = uuid.uuid4().hex
    with closing(_connect()) as db, db:
        db.execute(
            "INSERT INTO conversation_sessions (id, founder_id, language, stage, state_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (session_id, founder_id, language, stage, _sealed_state(founder_id, state)),
        )
    return session_id


def get_conversation_session(session_id: str, founder_id: int):
    with closing(_connect()) as db:
        row = db.execute(
            "SELECT * FROM conversation_sessions WHERE id = ? AND founder_id = ?",
            (session_id, founder_id),
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["state"] = json.loads(secretbox.unseal(founder_id, result.pop("state_json")))
    return result


def update_conversation_session(session_id: str, founder_id: int, language: str, stage: str, state: dict):
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE conversation_sessions SET language = ?, stage = ?, state_json = ? "
            "WHERE id = ? AND founder_id = ?",
            (language, stage, _sealed_state(founder_id, state), session_id, founder_id),
        )
        return cursor.rowcount == 1


def create_open_thread(founder_id: int, kind: str, *, entry_id=None, params=None, due_on=None):
    thread_id = uuid.uuid4().hex
    with closing(_connect()) as db, db:
        db.execute(
            "INSERT INTO open_threads (id, founder_id, kind, entry_id, params_json, due_on) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, founder_id, kind, entry_id, json.dumps(params or {}, ensure_ascii=False), due_on),
        )
    return thread_id


def list_open_threads(founder_id: int):
    with closing(_connect()) as db:
        rows = db.execute(
            "SELECT * FROM open_threads WHERE founder_id = ? AND status = 'open' "
            "ORDER BY COALESCE(due_on, created_at), created_at",
            (founder_id,),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["params"] = json.loads(item.pop("params_json"))
        result.append(item)
    return result


def close_open_thread(thread_id: str, founder_id: int):
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE open_threads SET status = 'closed' WHERE id = ? AND founder_id = ? AND status = 'open'",
            (thread_id, founder_id),
        )
        return cursor.rowcount == 1


def confirm_open_dues_thread(thread_id: str, founder_id: int, *, channel="browser"):
    """Append a grade-C dues_paid fact for the full amount on a confirmed dues thread."""
    business_date = datetime.now(INDIA_TIME).date().isoformat()
    with closing(_connect()) as db, db:
        row = db.execute(
            "SELECT t.entry_id, e.person, e.amount FROM open_threads t "
            "JOIN entries e ON e.id = t.entry_id "
            "WHERE t.id = ? AND t.founder_id = ? AND t.kind = 'unpaid_dues' "
            "AND t.status = 'open' AND e.entry_type = 'owed_to_me'",
            (thread_id, founder_id),
        ).fetchone()
        if row is None or row["amount"] is None:
            return False
        facts = {"sold": [], "spent": [], "owed_to_me": [],
                 "dues_paid": [{"person": row["person"], "amount": row["amount"]}]}
        turn_id = _insert_turn(db, founder_id, channel, "Confirmed an earlier business amount was paid.",
                               "text", facts, None)
        _insert_entries(db, founder_id, turn_id, facts, business_date, "self_reported")
        db.execute(
            "UPDATE open_threads SET status = 'closed' WHERE id = ? AND founder_id = ?",
            (thread_id, founder_id),
        )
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


def set_card_sharing(founder_id: int, shared: bool):
    with closing(_connect()) as db, db:
        cursor = db.execute(
            "UPDATE founders SET share_card = ? WHERE id = ? AND deleted_at IS NULL",
            (int(bool(shared)), founder_id),
        )
        return cursor.rowcount == 1


def public_card(slug: str):
    """Return aggregate-only Saakh Card data when the founder opted in."""
    with closing(_connect()) as db:
        founder = db.execute(
            "SELECT id, share_card, is_demo FROM founders WHERE slug = ? AND deleted_at IS NULL",
            (slug,),
        ).fetchone()
        if founder is None:
            return None
        if not founder["share_card"]:
            return {"shared": False, "message": "This Saakh Card is not shared."}
        entries = [dict(row) for row in db.execute(
            "SELECT * FROM entries WHERE founder_id = ? ORDER BY id", (founder["id"],)
        )]
        is_demo = bool(founder["is_demo"])
    days = sorted({row["entry_date"] for row in entries})
    sales_by_day = {}
    grades = {"A": 0, "B": 0, "C": 0}
    for row in entries:
        grade = (row.get("grade") or "").upper()
        if grade in grades:
            grades[grade] += 1
        if row["entry_type"] != "sold" or row.get("quantity") is None or row.get("unit_price") is None:
            continue
        sales_by_day[row["entry_date"]] = sales_by_day.get(row["entry_date"], 0.0) + (
            float(row["quantity"]) * float(row["unit_price"])
        )
    sales_values = [round(value, 2) for value in sales_by_day.values()]
    return {
        "shared": True,
        "date_range": {"from": days[0], "to": days[-1]} if days else None,
        "business_days_recorded": len(days),
        "sales_range": {"min": min(sales_values), "max": max(sales_values)} if sales_values else None,
        "grade_mix": grades,
        "hash_chain_status": "Verified" if chain.verify_chain(entries) else "Broken",
        "is_demo": is_demo,
        "demo_badge": "Synthetic demo data · DEMO ONLY" if is_demo else None,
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
