"""Founder identity, consent, PIN protection, and account deletion."""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app import store
from app.i18n import get_language

CONSENT_VERSION = "v2"  # v2: one line, which also names online AI services.
PIN_MAX_ATTEMPTS = 5
PIN_LOCKOUT_MINUTES = 15
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32


class ConsentRequired(PermissionError):
    pass


class IdentityError(ValueError):
    pass


class IdentityConfigurationError(IdentityError):
    pass


class InvalidPin(IdentityError):
    pass


class PinLocked(IdentityError):
    pass


class PinNotSet(IdentityError):
    pass


def normalise_phone(raw):
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    if len(digits) != 12 or not digits.startswith("91"):
        raise ValueError("Enter a valid Indian phone number.")
    return "+" + digits


def _hash_key():
    key = os.environ.get("PHONE_HASH_KEY", "")
    if len(key.encode("utf-8")) < 32:
        raise IdentityConfigurationError("PHONE_HASH_KEY must contain at least 32 characters.")
    return key.encode("utf-8")


def phone_hash(raw):
    normalized = normalise_phone(raw).encode("utf-8")
    return hmac.new(_hash_key(), b"phone:" + normalized, hashlib.sha256).hexdigest()


def token_hash(token):
    if not isinstance(token, str) or len(token) < 24:
        raise ValueError("Browser token is missing or invalid.")
    return hmac.new(_hash_key(), b"browser:" + token.encode("utf-8"), hashlib.sha256).hexdigest()


def new_browser_token():
    return secrets.token_urlsafe(32)


def _public_founder(row):
    return {"id": row["id"], "slug": row["slug"], "is_demo": bool(row["is_demo"]),
            "language": row["language"] or "ta-IN"}


def identify_or_create(
    channel,
    caller_number=None,
    browser_token=None,
    *,
    consent=False,
    display_name="New founder",
    language=None,
):
    """Find a consented founder, or create one only after explicit consent."""
    if language is not None:
        get_language(language)
    if channel == "browser":
        identity_hash = token_hash(browser_token)
        column = "browser_token_hash"
    else:
        identity_hash = phone_hash(caller_number)
        column = "phone_hash"
    with store.closing(store._connect()) as db:
        row = db.execute(
            f"SELECT * FROM founders WHERE {column} = ? AND deleted_at IS NULL", (identity_hash,)
        ).fetchone()
        if row is not None:
            if not row["consent_at"]:
                if not consent:
                    raise ConsentRequired("Consent is required before this profile can be used.")
                store.record_consent(row["id"], version=CONSENT_VERSION)
                row = db.execute("SELECT * FROM founders WHERE id = ?", (row["id"],)).fetchone()
            if language is not None:
                store.set_founder_language(row["id"], language)
                row = db.execute("SELECT * FROM founders WHERE id = ?", (row["id"],)).fetchone()
            return _public_founder(row)
    if not consent:
        raise ConsentRequired("Consent is required before a profile can be created.")
    slug = secrets.token_urlsafe(12)
    consent_at = datetime.now(timezone.utc).isoformat()
    try:
        with store.closing(store._connect()) as db, db:
            cursor = db.execute(
                f"INSERT INTO founders (slug, display_name, {column}, consent_at, consent_version, language) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (slug, display_name[:80], identity_hash, consent_at, CONSENT_VERSION, language or "ta-IN"),
            )
            row = db.execute("SELECT * FROM founders WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return _public_founder(row)
    except sqlite3.IntegrityError:
        with store.closing(store._connect()) as db:
            row = db.execute(
                f"SELECT * FROM founders WHERE {column} = ? AND deleted_at IS NULL", (identity_hash,)
            ).fetchone()
            if row is None:
                raise
            if not row["consent_at"]:
                if not consent:
                    raise ConsentRequired("Consent is required before this profile can be used.")
                store.record_consent(row["id"], version=CONSENT_VERSION)
                row = db.execute("SELECT * FROM founders WHERE id = ?", (row["id"],)).fetchone()
            if language is not None:
                store.set_founder_language(row["id"], language)
                row = db.execute("SELECT * FROM founders WHERE id = ?", (row["id"],)).fetchone()
            return _public_founder(row)


def _pin_digest(pin, salt):
    return hashlib.scrypt(
        pin.encode("utf-8"), salt=bytes.fromhex(salt), n=SCRYPT_N, r=SCRYPT_R,
        p=SCRYPT_P, dklen=SCRYPT_DKLEN,
    ).hex()


def _validate_pin(pin):
    if not isinstance(pin, str) or not re.fullmatch(r"\d{4}", pin):
        raise ValueError("PIN must contain exactly four digits.")


def set_pin(founder_id, pin, *, current_pin=None):
    """Set a new four-digit PIN, checking the old PIN when changing one."""
    _validate_pin(pin)
    founder = store.get_founder(founder_id)
    if founder is None:
        raise IdentityError("Profile was not found.")
    if founder["pin_hash"]:
        if current_pin is None:
            raise InvalidPin("Enter the current PIN to change it.")
        verify_pin(founder_id, current_pin)
    salt = secrets.token_bytes(16).hex()
    digest = _pin_digest(pin, salt)
    if not store.save_pin(founder_id, f"{salt}:{digest}"):
        raise IdentityError("Profile was not found.")


def verify_pin(founder_id, pin):
    """Verify a PIN and lock the profile for 15 minutes after five failures."""
    _validate_pin(pin)
    now = datetime.now(timezone.utc)
    outcome = "valid"
    with store.closing(store._connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        founder = db.execute(
            "SELECT pin_hash, pin_failed, pin_locked_until FROM founders "
            "WHERE id = ? AND deleted_at IS NULL", (founder_id,),
        ).fetchone()
        if founder is None:
            db.rollback()
            raise IdentityError("Profile was not found.")
        if not founder["pin_hash"]:
            db.rollback()
            raise PinNotSet("Set a PIN before using this action.")
        if founder["pin_locked_until"]:
            locked_until = datetime.fromisoformat(founder["pin_locked_until"])
            if locked_until > now:
                db.rollback()
                raise PinLocked("PIN checks are temporarily locked. Try again later.")
        salt, expected = founder["pin_hash"].split(":", 1)
        actual = _pin_digest(pin, salt)
        if hmac.compare_digest(actual, expected):
            db.execute("UPDATE founders SET pin_failed = 0, pin_locked_until = NULL WHERE id = ?", (founder_id,))
        else:
            failures = founder["pin_failed"] + 1
            locked_until = None
            if failures >= PIN_MAX_ATTEMPTS:
                locked_until = (now + timedelta(minutes=PIN_LOCKOUT_MINUTES)).isoformat()
                outcome = "locked"
            else:
                outcome = "invalid"
            db.execute(
                "UPDATE founders SET pin_failed = ?, pin_locked_until = ? WHERE id = ?",
                (failures, locked_until, founder_id),
            )
        db.commit()
    if outcome == "locked":
        raise PinLocked("Too many wrong PIN attempts. Try again in 15 minutes.")
    if outcome == "invalid":
        raise InvalidPin("PIN is incorrect.")
    return True


def delete_founder(founder_id, pin):
    verify_pin(founder_id, pin)
    return store.delete_founder(founder_id)
