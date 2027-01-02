"""Minimal Gemini Interactions REST client with no credential logging."""

import http.client
import json
import os
import socket
import ssl
import urllib.error
import urllib.request
from functools import partial

from app import paid

ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/interactions"
LOW_THINKING_MODELS = {"gemini-3.8-flash", "gemini-4-hydrogen", "gemini-helium"}


def generation_config(model, max_tokens, *, tool_choice=None):
    """Use a supported low level for known models, and provider defaults otherwise."""
    settings = {"max_output_tokens": max_tokens}
    if model in LOW_THINKING_MODELS:
        settings["thinking_level"] = "low"
    if tool_choice is not None:
        settings["tool_choice"] = tool_choice
    return settings


class GeminiError(RuntimeError):
    def __init__(self, status, body, *, category=None):
        super().__init__(f"Gemini request failed (HTTP {status})")
        self.status = status
        self.body = body
        self.category = category


class _TrackedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args, progress, **kwargs):
        self.progress = progress
        super().__init__(*args, **kwargs)

    def connect(self):
        self.progress["stage"] = "connect"
        super().connect()
        self.progress["stage"] = "upload"

    def getresponse(self):
        self.progress["stage"] = "response_headers"
        return super().getresponse()


class _TrackedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, progress):
        super().__init__()
        self.progress = progress

    def https_open(self, request):
        connection = partial(_TrackedHTTPSConnection, progress=self.progress)
        return self.do_open(connection, request, context=self._context, check_hostname=self._check_hostname)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _tracked_open(request, timeout, progress):
    opener = urllib.request.build_opener(_TrackedHTTPSHandler(progress), _NoRedirect())
    return opener.open(request, timeout=timeout)


def check_connectivity(timeout=10):
    """Check the same HTTPS route without sending a key or a model request."""
    progress = {}
    request = urllib.request.Request(ENDPOINT, method="GET")
    try:
        with _tracked_open(request, timeout, progress) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except urllib.error.URLError as exc:
        raise _transport_error(exc.reason, progress.get("stage")) from None
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc, progress.get("stage")) from None


def _transport_error(reason, stage=None):
    # Do not expose raw exception messages, which can contain proxy credentials.
    if isinstance(reason, socket.gaierror):
        return GeminiError(0, "DNS lookup failed. Check the network and DNS settings.", category="dns_error")
    if isinstance(reason, ssl.SSLCertVerificationError):
        return GeminiError(0, "TLS certificate verification failed. Check the system clock and trusted certificates.", category="tls_error")
    if isinstance(reason, ssl.SSLError):
        return GeminiError(0, "TLS handshake failed. Check the network or proxy configuration.", category="tls_error")
    if isinstance(reason, TimeoutError):
        if stage in {"connect", "upload", "response_headers", "response_body"}:
            detail = {"connect": "connecting or negotiating TLS", "upload": "sending the request",
                      "response_headers": "waiting for response headers", "response_body": "reading the response"}[stage]
            return GeminiError(0, f"Timed out while {detail}.", category=f"timeout_{stage}")
        return GeminiError(0, "The connection timed out. Check the network and try again.", category="timeout")
    if isinstance(reason, ConnectionError):
        return GeminiError(0, "The connection was refused or interrupted. Check the network or proxy configuration.", category="connection_error")
    return GeminiError(0, "Network request failed. Check the network or proxy configuration.", category="network_error")


def request_interaction(payload, *, key=None, opener=None, timeout=30):
    key = key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise GeminiError(0, "GEMINI_API_KEY is not set in the process environment.", category="missing_key")
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST",
    )
    if opener is None:
        paid.begin("gemini", "llm_calls")
        try:
            result = _send(request, None, timeout, key)
        except GeminiError as exc:
            paid.record("gemini", failed_calls=1)
            if exc.category != "http_error":  # It may have been answered, and billed, without us hearing it.
                paid.record_tokens("gemini", None, request_size=len(request.data))
            raise
        paid.record_tokens("gemini", result.get("usage"), request_size=len(request.data))
        return result
    return _send(request, opener, timeout, key)


def _send(request, opener, timeout, key):
    progress = {}
    try:
        open_request = opener or (lambda req, timeout: _tracked_open(req, timeout, progress))
        with open_request(request, timeout=timeout) as response:
            progress["stage"] = "response_body"
            raw = response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read(8192).decode("utf-8", "replace").replace(key, "[redacted]")
        raise GeminiError(exc.code, body, category="http_error") from None
    except urllib.error.URLError as exc:
        raise _transport_error(exc.reason, progress.get("stage")) from None
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc, progress.get("stage")) from None
    except ValueError:
        raise GeminiError(0, "The local HTTP request could not be constructed. Check the configuration.", category="invalid_request") from None
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise GeminiError(0, "Gemini returned an invalid UTF-8 response.", category="invalid_utf8") from None
    try:
        result = json.loads(decoded)
    except json.JSONDecodeError:
        raise GeminiError(0, "Gemini returned a non-JSON response. Check for a network sign-in or proxy page.", category="invalid_json") from None
    if not isinstance(result, dict):
        raise GeminiError(0, "Gemini returned an unexpected JSON response.", category="invalid_response")
    return result


def text_step(role, text):
    return {"type": role, "content": [{"type": "text", "text": text}]}


def output_text(steps):
    return "\n".join(
        part.get("text", "") for step in steps if step.get("type") == "model_output"
        for part in step.get("content", []) if isinstance(part, dict) and part.get("type") == "text"
    ).strip()
