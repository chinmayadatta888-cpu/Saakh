"""Plain functions joining speech, extraction, storage, insight, and reply."""

import logging
import math
import time
import wave
from pathlib import Path

from app import card_urls, compute, extract, insight, store, stt, tts, usage as usage_meter
from app.i18n import get_language
from app.config import (
    MAX_AUDIO_SECONDS,
)

LOG = logging.getLogger(__name__)


def _optional_card_url(slug):
    try:
        return card_urls.card_links(slug)["card_url"]
    except (ValueError, RuntimeError):
        return None


def _founder_parts(founder):
    if isinstance(founder, dict):
        founder_id = founder.get("id")
        slug = founder.get("slug")
    else:
        founder_id = founder
        record = store.get_founder(founder_id)
        slug = record["slug"] if record else None
    if not isinstance(founder_id, int) or not slug:
        raise ValueError("A valid founder profile is required.")
    return founder_id, slug


def audio_duration_seconds(path):
    try:
        from mutagen import File as AudioFile

        media = AudioFile(path)
        duration = float(media.info.length) if media is not None else 0.0
        if math.isfinite(duration) and duration > 0:
            return duration
    except Exception:
        pass
    try:
        with wave.open(str(path), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
            if math.isfinite(duration) and duration > 0:
                return duration
    except (OSError, wave.Error, ZeroDivisionError):
        pass
    # REST transcription is limited to 30 seconds, so unknown metadata uses
    # the maximum permitted duration as a conservative estimate.
    return float(MAX_AUDIO_SECONDS)


def _estimate_cost(duration_seconds, speech, usage):
    cost, breakdown = usage_meter.estimate_turn_cost(
        stt_audio_seconds=duration_seconds,
        tts_characters=speech.get("characters", 0),
        input_tokens=usage.get("input_tokens", 0),
        cached_input_tokens=usage.get("cached_input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
    )
    breakdown["extraction_inr"] = breakdown["llm_inr"]
    call_audio_seconds = max(0.0, float(duration_seconds or 0)) + float(
        speech.get("audio_seconds", 0) or 0
    )
    if call_audio_seconds <= 0:
        call_audio_seconds = max(float(speech.get("latency_ms", 0) or 0) / 1000, 0.001)
    estimate = {
        "estimated_inr": cost,
        "rate_inr_per_minute": usage_meter.rolling_rate_per_minute([
            {"cost_inr": cost, "duration_seconds": call_audio_seconds}
        ]),
        "call_audio_seconds": round(call_audio_seconds, 3),
        "stt_audio_seconds": round(max(0.0, float(duration_seconds or 0)), 3),
        "llm_input_tokens": int(usage.get("input_tokens", 0) or 0),
        "llm_cached_input_tokens": int(usage.get("cached_input_tokens", 0) or 0),
        "llm_output_tokens": int(usage.get("output_tokens", 0) or 0),
        "tts_characters": int(speech.get("characters", 0) or 0),
        "llm_usage_estimated": bool(usage.get("estimated", False)),
        "retries": int(usage.get("retries", 0) or 0),
        "breakdown_inr": breakdown,
        "basis": "published_payg_rates_and_recorded_audio_duration",
    }
    return cost, breakdown, estimate


def _timing_aliases(timings):
    return {
        **{key: value for key, value in timings.items() if key != "total"},
        "stt_ms": int(timings.get("stt", 0) or 0),
        "extract_ms": int(timings.get("extract", 0) or 0),
        "plan_ms": int(timings.get("plan", 0) or 0),
        "rewrite_ms": int(timings.get("rewrite", 0) or 0),
        "tts_ms": int(timings.get("tts", 0) or 0),
        "total_ms": int(timings.get("total", 0) or 0),
    }


def _run_transcript(transcript, founder, mode, channel, clients, timings, duration_seconds, language):
    founder_id, slug = _founder_parts(founder)

    started = time.perf_counter()
    facts, usage = extract.extract_with_usage(transcript, client=clients.get("extract"))
    extract.validate_facts(facts)
    timings["extract"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline stage=extract founder_id=%s elapsed_ms=%s", founder_id, timings["extract"])

    started = time.perf_counter()
    turn_id, saved_count = store.save_turn_with_entries(
        founder_id,
        channel,
        transcript,
        mode,
        facts,
        latency_ms=round(sum(timings.values())),
    )
    timings["save"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline stage=save founder_id=%s elapsed_ms=%s entries=%s", founder_id, timings["save"], saved_count)

    started = time.perf_counter()
    saved_insight = insight.make_insight(founder_id, turn_id, language=language)
    timings["insight"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline stage=insight founder_id=%s elapsed_ms=%s rule=%s",
             founder_id, timings["insight"], saved_insight["rule"])

    started = time.perf_counter()
    speech = tts.synthesize(
        saved_insight["text"], language_code=language, client=clients.get("tts")
    )
    timings["tts"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline stage=tts founder_id=%s elapsed_ms=%s", founder_id, timings["tts"])

    turn_entries = [
        {"entry_type": "sold", "quantity": row.get("quantity"), "unit_price": row.get("unit_price")}
        for row in facts["sold"]
    ] + [
        {"entry_type": "spent", "amount": row.get("amount")}
        for row in facts["spent"]
    ] + [
        {"entry_type": "owed_to_me", "amount": row.get("amount")}
        for row in facts["owed_to_me"]
    ]
    incomplete = compute.window_totals(turn_entries)["incomplete"]
    cost, breakdown, cost_estimate = _estimate_cost(duration_seconds, speech, usage)
    return {
        "transcript": transcript,
        "facts": facts,
        "saved_entry_count": saved_count,
        "insight": {
            "rule": saved_insight["rule"],
            "text": saved_insight["text"],
            "language": saved_insight["language"],
            "basis": saved_insight["basis"],
        },
        "audio_b64": speech["audio_b64"],
        "card_url": _optional_card_url(slug),
        "timings_ms": _timing_aliases(timings),
        "incomplete_count": incomplete,
        "estimated_cost_inr": cost,
        "estimated_cost_breakdown": breakdown,
        "cost_estimate": cost_estimate,
    }


def process_audio(path, founder, mode=None, *, language="ta-IN", clients=None, channel="browser"):
    """Run a local audio file through STT, facts, records, insight, and TTS."""
    settings = get_language(language)
    mode = mode or settings.default_stt_mode
    clients = clients or {}
    started = time.perf_counter()
    duration_seconds = audio_duration_seconds(path)
    if duration_seconds > MAX_AUDIO_SECONDS:
        raise ValueError("Audio must be 30 seconds or shorter for this service.")
    stage_started = time.perf_counter()
    stt_result = stt.transcribe_file(
        path, mode=mode, language_code=language, client=clients.get("stt"),
        return_metadata=True,
    )
    if isinstance(stt_result, dict):
        transcript = stt_result.get("transcript")
        detected_language = stt_result.get("language_code") or "not-reported"
    else:
        transcript, detected_language = stt_result, "not-reported"
    stt_ms = round((time.perf_counter() - stage_started) * 1000)
    LOG.info("Pipeline stage=stt elapsed_ms=%s requested_language=%s detected_language=%s",
             stt_ms, language, detected_language)
    if not isinstance(transcript, str) or not transcript.strip():
        raise stt.TranscriptionError("No speech was detected. Please try a clearer audio clip.")
    timings = {"stt": stt_ms}
    result = _run_transcript(
        transcript, founder, mode, channel, clients, timings, duration_seconds, language
    )
    result["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000)
    result["timings_ms"] = _timing_aliases(result["timings_ms"])
    LOG.info("Pipeline complete founder_id=%s timings_ms=%s estimated_cost_inr=%.4f",
             _founder_parts(founder)[0], result["timings_ms"], result["estimated_cost_inr"])
    return result


def process_text(transcript, founder, *, language="ta-IN", clients=None, channel="caller"):
    """Run an existing transcript through facts, records, insight, and TTS."""
    get_language(language)
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("Transcript must not be empty.")
    clients = clients or {}
    started = time.perf_counter()
    result = _run_transcript(
        transcript.strip(), founder, "text", channel, clients, {}, 0.0, language
    )
    result["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000)
    result["timings_ms"] = _timing_aliases(result["timings_ms"])
    LOG.info("Pipeline complete founder_id=%s timings_ms=%s estimated_cost_inr=%.4f",
             _founder_parts(founder)[0], result["timings_ms"], result["estimated_cost_inr"])
    return result
