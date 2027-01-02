"""Name what went wrong with an outside service, without exposing keys or request content."""

import json
import re
import socket
import ssl
import urllib.error

# "blocked" and "budget" are our own stops, made before anything was sent. See app/paid.py.
KINDS = ("timeout", "unreachable", "credits", "key", "busy", "service", "internal", "blocked", "budget")
_SAFE_CODE = re.compile(r"[A-Za-z0-9_.-]{1,60}")


def _codes(body):
    """Provider error codes only. Messages are skipped because they can quote the request."""
    if isinstance(body, str):
        try:
            body = json.loads(body)
        except ValueError:
            return []
    if isinstance(body, list):
        body = body[0] if body else {}
    error = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        return []
    found = [error.get("code"), error.get("status"), error.get("type")]
    found += [item.get("reason") for item in error.get("details") or [] if isinstance(item, dict)]
    return [code for code in found if isinstance(code, str) and _SAFE_CODE.fullmatch(code)]


def cause(exc):
    """A label for logs that keeps a rate limit (429), an overloaded service (503) and a timeout apart."""
    kind, status, _reason = classify(exc)
    return {429: "rate_limited", 503: "overloaded"}.get(status, kind) if kind == "busy" else kind


def classify(exc):
    """Return (kind, http_status or None, short reason) for any provider exception."""
    if getattr(exc, "kind", None) in KINDS:
        return exc.kind, getattr(exc, "status_code", None), getattr(exc, "reason", "")
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None) or None
    codes = _codes(getattr(exc, "body", None))
    category = getattr(exc, "category", None)
    reason = ",".join(codes) or category or type(exc).__name__
    text = reason.casefold()
    if category and category.startswith("chain_"):
        return category.removeprefix("chain_"), None, "every configured model failed"
    if category == "missing_key":
        return "key", None, "GEMINI_API_KEY is not set"
    if isinstance(exc, KeyError) and str(exc.args[0]).endswith("_API_KEY"):
        return "key", None, f"{exc.args[0]} is not set"
    if status == 402 or "insufficient_quota" in text or "credit" in text:
        return "credits", status, reason
    if status in (401, 403) or "api_key" in text:
        return "key", status, reason
    if status == 408 or status == 504 or "timeout" in text or "timed out" in text:
        return "timeout", status, reason
    if status == 429 or status == 503:
        return "busy", status, reason
    if status:
        return "service", status, reason
    # Other OSErrors, such as a full disk, are this computer's problem and not the service's.
    if isinstance(exc, (ConnectionError, socket.gaierror, ssl.SSLError, urllib.error.URLError)) or \
            type(exc).__module__.partition(".")[0] in {"httpx", "httpcore"}:
        return "unreachable", None, reason
    if category:
        return ("service" if category.startswith("invalid_") else "unreachable"), None, reason
    return "internal", None, reason
