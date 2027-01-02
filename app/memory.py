"""What Saakh remembers about one persona: preferences, facts, call notes and active days.

Every function takes a founder_id and touches only that persona's rows. Personal text is encrypted
(app/secretbox.py). Recorded sales, costs and dues stay in the hash-chained entries table.
"""

from datetime import date, datetime
import json
import logging
import re

from app import live, secretbox, store
from app.amounts import amounts

LOG = logging.getLogger(__name__)
ADDRESSES = ("none", "sir", "garu", "anna", "akka", "custom")
REPLY_LENGTHS = ("short", "normal", "detailed")
FORMALITIES = ("polite", "normal", "casual")
DEFAULTS = {"user_name": None, "address": None, "address_custom": None, "assistant_name": None,
            "reply_length": "normal", "formality": "normal"}
_SEALED_PREFERENCES = ("user_name", "address_custom", "assistant_name")

FACT_KINDS = ("business_type", "location", "product", "customer_due", "goal", "constraint", "decision")
SINGLE = {"business_type", "location"}  # A new one replaces the old one.
NAMED = {"product", "customer_due"}  # One for each name.
KEEP = {"product": 20, "customer_due": 20, "goal": 5, "constraint": 5, "decision": 3}
FACT_FIELDS = ("name", "text", "cost", "price", "unit", "amount")
SAME_TEXT = 0.7

MAX_OPEN_ITEMS = 5
MEMORY_BUDGET_TOKENS = 600


def _today():
    return datetime.now(store.INDIA_TIME).date()


def _now():
    return datetime.now(store.INDIA_TIME).isoformat(timespec="seconds")


# Preferences

def preferences(founder_id):
    with store.closing(store._connect()) as db:
        row = db.execute("SELECT * FROM preferences WHERE founder_id = ?", (founder_id,)).fetchone()
    if row is None:
        return dict(DEFAULTS)
    return {key: secretbox.unseal(founder_id, row[key]) if key in _SEALED_PREFERENCES else row[key]
            for key in DEFAULTS}


def save_preferences(founder_id, changes):
    """Store the given preferences and return all of them. The values are checked by app/preferences.py."""
    if not changes or set(changes) - set(DEFAULTS):
        raise ValueError("Unknown or missing preference.")
    values = {key: secretbox.seal(founder_id, value) if key in _SEALED_PREFERENCES else value
              for key, value in changes.items()}
    with store.closing(store._connect()) as db, db:
        db.execute("INSERT OR IGNORE INTO preferences (founder_id, updated_at) VALUES (?, ?)", (founder_id, _now()))
        db.execute(f"UPDATE preferences SET {', '.join(f'{key} = ?' for key in values)}, updated_at = ? "
                   "WHERE founder_id = ?", (*values.values(), _now(), founder_id))
    return preferences(founder_id)


# Facts

def facts(founder_id):
    """Everything remembered about the business, oldest first."""
    with store.closing(store._connect()) as db:
        rows = db.execute("SELECT * FROM facts WHERE founder_id = ? ORDER BY said_on, id", (founder_id,)).fetchall()
    return [{**json.loads(secretbox.unseal(founder_id, row["details"])),
             **{key: row[key] for key in ("id", "kind", "source", "confidence", "said_on")}} for row in rows]


def _same_fact(old, new):
    if old["kind"] != new["kind"]:
        return False
    if new["kind"] in SINGLE:
        return True
    if new["kind"] in NAMED:
        return (old.get("name") or "").casefold() == (new.get("name") or "").casefold()
    return live.similar(old.get("text") or "", new.get("text") or "") >= SAME_TEXT


def _store_facts(db, founder_id, new_facts, known, said_on):
    known = list(known)
    for fact in new_facts:
        kind, confidence = fact["kind"], fact.get("confidence", "clear")
        if kind not in FACT_KINDS or confidence not in ("clear", "unsure"):
            raise ValueError("Unknown kind of fact.")
        details = {key: fact[key] for key in FACT_FIELDS if fact.get(key) is not None}
        old = next((row for row in known if _same_fact(row, {**details, "kind": kind})), None)
        if old:
            if fact.get("settled"):
                db.execute("DELETE FROM facts WHERE id = ? AND founder_id = ?", (old["id"], founder_id))
                known.remove(old)
                continue
            if confidence == "unsure" and old["confidence"] == "clear":
                continue  # A guess never replaces something that was said plainly.
            if kind in NAMED:  # A new price leaves the known cost as it was.
                details = {**{key: old[key] for key in FACT_FIELDS if old.get(key) is not None}, **details}
            db.execute("DELETE FROM facts WHERE id = ? AND founder_id = ?", (old["id"], founder_id))
            known.remove(old)
        elif fact.get("settled"):
            continue
        row_id = db.execute(
            "INSERT INTO facts (founder_id, kind, details, source, confidence, said_on) VALUES (?, ?, ?, 'user_said', ?, ?)",
            (founder_id, kind, secretbox.seal(founder_id, json.dumps(details, ensure_ascii=False)),
             confidence, said_on)).lastrowid
        known.append({**details, "id": row_id, "kind": kind, "confidence": confidence, "said_on": said_on})
        same_kind = [row for row in known if row["kind"] == kind]
        for extra in same_kind[:max(0, len(same_kind) - KEEP.get(kind, 1))]:
            db.execute("DELETE FROM facts WHERE id = ? AND founder_id = ?", (extra["id"], founder_id))
            known.remove(extra)


def remember(founder_id, new_facts, *, said_on=None):
    known = facts(founder_id)
    with store.closing(store._connect()) as db, db:
        _store_facts(db, founder_id, new_facts, known, said_on or _today().isoformat())


# Calls

def add_to_call(founder_id, session_id, language, user_text, reply):
    """Keep one exchange until the notes of the call are written, and count today as an active day."""
    with store.closing(store._connect()) as db, db:
        for role, text in (("user", user_text), ("assistant", reply)):
            if text:
                db.execute(
                    "INSERT INTO call_messages (founder_id, session_id, language, role, content, said_at) "
                    "SELECT ?, id, ?, ?, ?, ? FROM conversation_sessions WHERE id = ? AND founder_id = ?",
                    (founder_id, language, role, secretbox.seal(founder_id, text), _now(), session_id, founder_id))
        db.execute("INSERT OR IGNORE INTO active_days (founder_id, day) SELECT id, ? FROM founders WHERE id = ?",
                   (_today().isoformat(), founder_id))


def call_messages(founder_id, session_id):
    with store.closing(store._connect()) as db:
        rows = db.execute("SELECT * FROM call_messages WHERE founder_id = ? AND session_id = ? ORDER BY id",
                          (founder_id, session_id)).fetchall()
    return [{**dict(row), "content": secretbox.unseal(founder_id, row["content"])} for row in rows]


def calls_without_notes(founder_id):
    with store.closing(store._connect()) as db:
        return [row[0] for row in db.execute(
            "SELECT session_id FROM call_messages WHERE founder_id = ? GROUP BY session_id ORDER BY MIN(id)",
            (founder_id,))]


def forget_words(founder_id, session_id, last_id):
    """Drop the words of a call up to one message."""
    with store.closing(store._connect()) as db, db:
        db.execute("DELETE FROM call_messages WHERE founder_id = ? AND session_id = ? AND id <= ?",
                   (founder_id, session_id, last_id))


def save_notes(founder_id, session_id, messages, *, language, summary, open_items, new_facts=(), made_by="model",
               keep_messages=False):
    """Write the notes and facts of a call and drop its words, in one transaction.

    Returns False if the persona or the call is gone by now, for example after "delete everything".
    """
    known = facts(founder_id)
    last = messages[-1]
    with store.closing(store._connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM call_messages WHERE id = ? AND founder_id = ? AND session_id = ?",
                          (last["id"], founder_id, session_id)).fetchone():
            return False
        db.execute("DELETE FROM call_notes WHERE founder_id = ? AND session_id = ? AND made_by = 'python'",
                   (founder_id, session_id))
        db.execute(
            "INSERT INTO call_notes (founder_id, session_id, call_date, language, summary, open_items, made_by) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (founder_id, session_id, last["said_at"][:10], language,
             secretbox.seal(founder_id, json.dumps(summary, ensure_ascii=False)),
             secretbox.seal(founder_id, json.dumps(open_items[:MAX_OPEN_ITEMS], ensure_ascii=False)), made_by))
        _store_facts(db, founder_id, new_facts, known, last["said_at"][:10])
        if not keep_messages:
            db.execute("DELETE FROM call_messages WHERE founder_id = ? AND session_id = ? AND id <= ?",
                       (founder_id, session_id, last["id"]))
        return True


def notes(founder_id, limit=2):
    """The latest call notes, newest first. The open items of the newest are the current ones."""
    with store.closing(store._connect()) as db:
        rows = db.execute("SELECT * FROM call_notes WHERE founder_id = ? ORDER BY id DESC LIMIT ?",
                          (founder_id, limit)).fetchall()
    return [{**dict(row), "summary": json.loads(secretbox.unseal(founder_id, row["summary"])),
             "open_items": json.loads(secretbox.unseal(founder_id, row["open_items"]))} for row in rows]


def open_items(founder_id):
    latest = notes(founder_id, 1)
    return latest[0]["open_items"] if latest else []


def days_active(founder_id):
    with store.closing(store._connect()) as db:
        return db.execute("SELECT COUNT(*) FROM active_days WHERE founder_id = ?", (founder_id,)).fetchone()[0]


def has_met(founder_id):
    """True once this persona has talked with Saakh, so that Saakh never introduces itself again."""
    return days_active(founder_id) > 0 or any(
        row["source"] != store.SAMPLE_SOURCE for row in store.list_entries(founder_id))  # A loaded sample is not a talk.


# The prompt

def tokens(text):
    """A cautious estimate: Indian scripts take several times as many tokens per letter as English."""
    latin = sum(character.isascii() for character in text)
    return round(latin / 3.5 + (len(text) - latin) / 1.5)


def _size(value):
    return tokens(json.dumps(value, ensure_ascii=False))


def _ago(day, today):
    days = (today - date.fromisoformat(day)).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


def stems(text):
    """The starts of the longer words, which survive case endings in Telugu and Tamil."""
    return {word[:4] for word in re.findall(r"[a-z\u0B80-\u0BFF\u0C00-\u0C7F]{4,}", text.casefold())}


_ALWAYS = {"business_type": 4, "goal": 3, "location": 2, "constraint": 2, "decision": 2}


def relevant(all_facts, talk):
    """Facts that share words with what is being discussed first, then the ones that always matter, then the newest."""
    talk = stems(talk)

    def score(pair):
        position, fact = pair
        words = stems(" ".join(str(fact.get(key) or "") for key in ("name", "text")))
        return (5 * len(words & talk) + _ALWAYS.get(fact["kind"], 0), position)

    return [fact for _, fact in sorted(enumerate(all_facts), key=score, reverse=True)]


def for_prompt(founder_id, talk="", *, budget=MEMORY_BUDGET_TOKENS, recorded_people=()):
    """The memory for one turn, never larger than the budget. The most useful parts go in first."""
    today = _today()
    recorded = {name.casefold() for name in recorded_people}
    latest = notes(founder_id)
    result = {}
    if days_active(founder_id):
        result["days_the_owner_has_talked_with_you"] = days_active(founder_id)

    def add(key, value):
        trial = {**result, key: [*result.get(key, []), value]}
        if _size(trial) <= budget:
            result[key] = trial[key]

    def note(row):
        return {"when": _ago(row["call_date"], today), "summary": " ".join(row["summary"])}

    for row in latest[:1]:
        add("notes_of_earlier_calls", note(row))
        for item in row["open_items"][:MAX_OPEN_ITEMS]:
            add("still_open", item)
    for fact in relevant(facts(founder_id), talk):
        if fact["kind"] == "customer_due" and (fact.get("name") or "").casefold() in recorded:
            continue  # The recorded dues are exact and up to date.
        add("owner_told_us", {"about": fact["kind"], **{key: fact[key] for key in FACT_FIELDS if key in fact},
                              "said": _ago(fact["said_on"], today),
                              **({"unsure": True} if fact["confidence"] == "unsure" else {})})
    for row in latest[1:]:
        add("notes_of_earlier_calls", note(row))
    return result


def known_numbers(memory):
    """Amounts inside the remembered sentences. Ages such as "3 days ago" are not figures of the shop."""
    texts = [*(memory.get("still_open") or []), *(row["summary"] for row in memory.get("notes_of_earlier_calls") or []),
             *(fact[key] for fact in memory.get("owner_told_us") or [] for key in ("text", "name", "unit") if key in fact)]
    return amounts(" \n ".join(texts))
