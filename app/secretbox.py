"""Encryption of personal text before it is written to SQLite (AES-256-GCM).

The key is derived from PHONE_HASH_KEY in the environment. Each text is bound to its persona, so a row
copied to another persona cannot be read there. Without the variable the text is stored as it is; the
server cannot create a persona in that case, so this happens only in scripts.
What this does not protect is listed in docs/privacy_security.md.
"""

import base64
from functools import lru_cache
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = "enc1:"
MIN_SECRET_BYTES = 32


class Unreadable(RuntimeError):
    """The text was encrypted with another key, or for another persona, or it was changed."""


@lru_cache(maxsize=4)
def _cipher(secret):
    return AESGCM(HKDF(hashes.SHA256(), 32, salt=None, info=b"saakh personal text v1").derive(secret))


def _current():
    secret = os.environ.get("PHONE_HASH_KEY", "").encode("utf-8")
    return _cipher(secret) if len(secret) >= MIN_SECRET_BYTES else None


def _owner(founder_id):
    return f"founder:{int(founder_id)}".encode("ascii")


def seal(founder_id, text):
    cipher = _current()
    if text is None or cipher is None:
        return text
    nonce = os.urandom(12)
    return PREFIX + base64.b64encode(nonce + cipher.encrypt(nonce, text.encode("utf-8"), _owner(founder_id))).decode("ascii")


def unseal(founder_id, stored):
    """The text. Rows written before encryption was added are returned as they are."""
    if stored is None or not stored.startswith(PREFIX):
        return stored
    cipher = _current()
    if cipher is None:
        raise Unreadable("PHONE_HASH_KEY is missing, so personal text cannot be read.")
    try:
        data = base64.b64decode(stored[len(PREFIX):], validate=True)
        return cipher.decrypt(data[:12], data[12:], _owner(founder_id)).decode("utf-8")
    except (InvalidTag, ValueError) as exc:
        raise Unreadable("Personal text could not be decrypted.") from exc
