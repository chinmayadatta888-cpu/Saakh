"""Minimal Gemini Interactions REST client with no credential logging."""

import json
import os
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
    def __init__(self, status, body):
        super().__init__(f"Gemini request failed (HTTP {status})")
        self.status = status
        self.body = body


def request_interaction(payload, *, key=None, opener=None):
    key = key or os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise GeminiError(0, "GEMINI_API_KEY is not set in the process environment.")
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST",
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read(8192).decode("utf-8", "replace").replace(key, "[redacted]")
        raise GeminiError(exc.code, body) from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise GeminiError(0, "Network or response decoding error.") from None


def text_step(role, text):
    return {"type": role, "content": [{"type": "text", "text": text}]}


def output_text(steps):
    return "\n".join(
        part.get("text", "") for step in steps if step.get("type") == "model_output"
        for part in step.get("content", []) if isinstance(part, dict) and part.get("type") == "text"
    ).strip()
