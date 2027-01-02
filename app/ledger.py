"""A local count of what each outside service was asked to do, per day.

Only numbers are kept: never a key, a recording, a question or an answer.
"""

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

PROJECT = Path(__file__).resolve().parent.parent
RATES = json.loads((PROJECT / "config" / "usage_rates.json").read_text(encoding="utf-8"))
MEASURES = ("stt_calls", "stt_seconds", "tts_calls", "tts_characters", "llm_calls", "input_tokens",
            "cached_input_tokens", "output_tokens", "estimated_token_calls", "search_calls", "failed_calls")
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))


def path():
    return Path(os.environ.get("USAGE_LEDGER_PATH") or PROJECT / "usage.db")


def today():
    return datetime.now(INDIA_TIME).date().isoformat()


def _open():
    connection = sqlite3.connect(path(), timeout=5)
    # A power cut may lose the last counts, which is fine, and no call has to wait for the disk.
    connection.execute("PRAGMA synchronous=OFF")
    connection.execute("CREATE TABLE IF NOT EXISTS usage (day TEXT, provider TEXT, source TEXT, measure TEXT, "
                       "amount REAL NOT NULL, PRIMARY KEY (day, provider, source, measure))")
    return connection


def add(provider, source, **counts):
    """Add to today's totals. `source` is "server" or "live_test"."""
    if provider not in RATES["rates"] or not set(counts) <= set(MEASURES):
        raise ValueError("Unknown provider or measure.")
    day = today()
    with closing(_open()) as connection, connection:
        connection.executemany(
            "INSERT INTO usage VALUES (?,?,?,?,?) ON CONFLICT (day, provider, source, measure) "
            "DO UPDATE SET amount = amount + excluded.amount",
            [(day, provider, source, name, float(amount)) for name, amount in counts.items() if amount])


def totals(day=None):
    """{(provider, source): {measure: amount}} for one day, today by default."""
    with closing(_open()) as connection:
        rows = connection.execute("SELECT provider, source, measure, amount FROM usage WHERE day = ?",
                                  (day or today(),)).fetchall()
    result = {}
    for provider, source, measure, amount in rows:
        result.setdefault((provider, source), {})[measure] = amount
    return result


def cost(provider, counts):
    """Estimated rupees per measure. Cached input is part of input, and has its own price."""
    rates = RATES["rates"][provider]
    counts = dict(counts)
    if "cached_input_tokens" in rates:
        counts["input_tokens"] = counts.get("input_tokens", 0) - counts.get("cached_input_tokens", 0)
    return {name: counts[name] * rate["rupees"] / rate["per"] for name, rate in rates.items() if counts.get(name)}


def spent(day=None):
    return sum(sum(cost(provider, counts).values()) for (provider, _source), counts in totals(day).items())
