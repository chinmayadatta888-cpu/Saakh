"""Tamper-evident hashes for each founder's ordered business entries."""

import hashlib
import json

GENESIS = "0" * 64
ENTRY_FIELDS = (
    "founder_id", "entry_date", "entry_type", "item", "person", "quantity",
    "unit", "unit_price", "amount", "source", "grade",
)


def canonical_entry(entry):
    """Return the stable JSON representation hashed into the entry chain."""
    values = {field: entry.get(field) for field in ENTRY_FIELDS}
    for name in ("quantity", "unit_price", "amount"):
        if values[name] is not None:
            values[name] = float(values[name])
    return json.dumps(
        values,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def entry_hash(previous_hash, entry):
    """Hash the preceding digest together with one canonical entry."""
    return hashlib.sha256((previous_hash + canonical_entry(entry)).encode("utf-8")).hexdigest()


def verify_chain(entries):
    """Return whether ordered rows form a valid per-founder chain."""
    entries = list(entries)
    if entries and all("id" in entry for entry in entries):
        entries.sort(key=lambda entry: entry["id"])
    previous = GENESIS
    for entry in entries:
        if entry.get("prev_hash") != previous or entry.get("hash") != entry_hash(previous, entry):
            return False
        previous = entry["hash"]
    return True
