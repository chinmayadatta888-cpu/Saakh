"""Minimal Gemini Interactions REST client with no credential logging."""

import http.client
import json
import os
import socket
import ssl
import urllib.error
import urllib.request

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


def _transport_error(reason):
    # Do not expose raw exception messages, which can contain proxy credentials.
    if isinstance(reason, socket.gaierror):
        return GeminiError(0, "DNS lookup failed. Check the network and DNS settings.", category="dns_error")
    if isinstance(reason, ssl.SSLCertVerificationError):
        return GeminiError(0, "TLS certificate verification failed. Check the system clock and trusted certificates.", category="tls_error")
    if isinstance(reason, ssl.SSLError):
        return GeminiError(0, "TLS handshake failed. Check the network or proxy configuration.", category="tls_error")
    if isinstance(reason, TimeoutError):
        return GeminiError(0, "The connection timed out. Check the network and try again.", category="timeout")
    if isinstance(reason, ConnectionError):
        return GeminiError(0, "The connection was refused or interrupted. Check the network or proxy configuration.", category="connection_error")
    return GeminiError(0, "Network request failed. Check the network or proxy configuration.", category="network_error")


def request_interaction(payload, *, key=None, opener=None):
    key = key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise GeminiError(0, "GEMINI_API_KEY is not set in the process environment.", category="missing_key")
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read(8192).decode("utf-8", "replace").replace(key, "[redacted]")
        raise GeminiError(exc.code, body, category="http_error") from None
    except urllib.error.URLError as exc:
        raise _transport_error(exc.reason) from None
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        raise _transport_error(exc) from None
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
