"""Usage counting and approximate published-rate cost estimates."""

from __future__ import annotations

import json
import math

from app import config


def _field(value, name, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def empty_token_usage():
    return {
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "calls": 0,
        "estimated": False,
    }


def _nonnegative_int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def response_token_usage(response, request_messages, output_value):
    """Use provider usage when available; otherwise flag a character-based estimate."""
    usage = _field(response, "usage")
    input_tokens = _nonnegative_int(_field(usage, "prompt_tokens"))
    if input_tokens is None:
        input_tokens = _nonnegative_int(_field(usage, "input_tokens"))
    output_tokens = _nonnegative_int(_field(usage, "completion_tokens"))
    if output_tokens is None:
        output_tokens = _nonnegative_int(_field(usage, "output_tokens"))

    details = _field(usage, "prompt_tokens_details", {}) or {}
    cached_tokens = _nonnegative_int(_field(details, "cached_tokens"))
    if cached_tokens is None:
        cached_tokens = _nonnegative_int(_field(usage, "cached_input_tokens"))
    if cached_tokens is None:
        cached_tokens = 0

    estimated = input_tokens is None or output_tokens is None
    if input_tokens is None:
        serialized = json.dumps(request_messages, ensure_ascii=False, separators=(",", ":"))
        input_tokens = math.ceil(len(serialized) / 4)
    if output_tokens is None:
        serialized = json.dumps(output_value, ensure_ascii=False, default=str, separators=(",", ":"))
        output_tokens = math.ceil(len(serialized) / 4)
    cached_tokens = min(cached_tokens, input_tokens)
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached_tokens,
        "output_tokens": output_tokens,
        "calls": 1,
        "estimated": estimated,
    }


def add_token_usage(total, call_usage):
    for key in ("input_tokens", "cached_input_tokens", "output_tokens", "calls"):
        total[key] = int(total.get(key, 0)) + int(call_usage.get(key, 0))
    total["estimated"] = bool(total.get("estimated") or call_usage.get("estimated"))
    return total


def estimate_turn_cost(*, stt_audio_seconds=0, tts_characters=0,
                       input_tokens=0, cached_input_tokens=0, output_tokens=0):
    """Estimate PAYG service charges; STT usage is billed up to the next second."""
    try:
        stt_seconds = max(0.0, float(stt_audio_seconds or 0))
    except (TypeError, ValueError):
        stt_seconds = 0.0
    try:
        characters = max(0, int(tts_characters or 0))
    except (TypeError, ValueError):
        characters = 0
    input_tokens = max(0, int(input_tokens or 0))
    cached_input_tokens = min(input_tokens, max(0, int(cached_input_tokens or 0)))
    output_tokens = max(0, int(output_tokens or 0))

    billable_stt_seconds = math.ceil(stt_seconds) if stt_seconds > 0 else 0
    stt_cost = billable_stt_seconds * config.STT_RUPEES_PER_MINUTE / 60
    tts_cost = characters * config.TTS_RUPEES_PER_1000_CHARACTERS / 1000
    uncached_input = input_tokens - cached_input_tokens
    llm_cost = (
        uncached_input * config.LLM_RUPEES_PER_MILLION_INPUT_TOKENS
        + cached_input_tokens * config.LLM_RUPEES_PER_MILLION_CACHED_INPUT_TOKENS
        + output_tokens * config.LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS
    ) / 1_000_000
    breakdown = {
        "stt_inr": round(stt_cost, 6),
        "llm_inr": round(llm_cost, 6),
        "tts_inr": round(tts_cost, 6),
        "stt_billable_seconds": billable_stt_seconds,
        "stt_audio_seconds": round(stt_seconds, 3),
        "llm_input_tokens": input_tokens,
        "llm_cached_input_tokens": cached_input_tokens,
        "llm_output_tokens": output_tokens,
        "tts_characters": characters,
    }
    return round(stt_cost + llm_cost + tts_cost, 6), breakdown


def rolling_rate_per_minute(samples):
    """Calculate weighted rolling rupees per minute from call audio durations."""
    duration = sum(max(0.0, float(item.get("duration_seconds", 0) or 0)) for item in samples)
    cost = sum(max(0.0, float(item.get("cost_inr", 0) or 0)) for item in samples)
    if duration <= 0:
        return 0.0
    return round(cost * 60 / duration, 6)
