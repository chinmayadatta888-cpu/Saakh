"""Plain functions joining speech, extraction, storage, insight, and reply."""

import logging
import math
import time
import wave
from pathlib import Path

from app import compute, extract, insight, store, stt, tts
from app.config import (
    LLM_RUPEES_PER_MILLION_INPUT_TOKENS,
    LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS,
    MAX_AUDIO_SECONDS,
    STT_RUPEES_PER_MINUTE,
    TTS_RUPEES_PER_1000_CHARACTERS,
)

LOG = logging.getLogger(__name__)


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
    except (OSError, ValueError, AttributeError, TypeError):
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


def _estimate_cost(duration_seconds, characters, usage):
    minutes = max(0.0, duration_seconds) / 60
    stt_cost = minutes * STT_RUPEES_PER_MINUTE
    tts_cost = max(0, characters) * TTS_RUPEES_PER_1000_CHARACTERS / 1000
    input_tokens = usage["input_tokens"]
    output_tokens = usage["output_tokens"]
    llm_cost = (
        input_tokens * LLM_RUPEES_PER_MILLION_INPUT_TOKENS
        + output_tokens * LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS
    ) / 1_000_000
    breakdown = {
        "stt_inr": round(stt_cost, 6),
        "extraction_inr": round(llm_cost, 6),
        "tts_inr": round(tts_cost, 6),
        "llm_input_tokens": input_tokens,
        "llm_output_tokens": output_tokens,
    }
    return round(stt_cost + llm_cost + tts_cost, 4), breakdown


def _run_transcript(transcript, founder, mode, channel, clients, timings, duration_seconds):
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
    saved_insight = insight.make_insight(founder_id, turn_id)
    timings["insight"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline stage=insight founder_id=%s elapsed_ms=%s rule=%s",
             founder_id, timings["insight"], saved_insight["rule"])

    started = time.perf_counter()
    speech = tts.synthesize(saved_insight["text_ta"], client=clients.get("tts"))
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
    cost, breakdown = _estimate_cost(duration_seconds, speech["characters"], usage)
    return {
        "transcript": transcript,
        "facts": facts,
        "saved_entry_count": saved_count,
        "insight": {
            "rule": saved_insight["rule"],
            "text_ta": saved_insight["text_ta"],
            "text_en": saved_insight["text_en"],
        },
        "audio_b64": speech["audio_b64"],
        "card_url": f"/api/founders/{slug}/summary",
        "timings_ms": timings,
        "incomplete_count": incomplete,
        "estimated_cost_inr": cost,
        "estimated_cost_breakdown": breakdown,
    }


def process_audio(path, founder, mode="codemix", *, clients=None, channel="browser"):
    """Run a local audio file through STT, facts, records, insight, and TTS."""
    clients = clients or {}
    started = time.perf_counter()
    duration_seconds = audio_duration_seconds(path)
    if duration_seconds > MAX_AUDIO_SECONDS:
        raise ValueError("Audio must be 30 seconds or shorter for this service.")
    stage_started = time.perf_counter()
    transcript = stt.transcribe_file(path, mode=mode, client=clients.get("stt"))
    stt_ms = round((time.perf_counter() - stage_started) * 1000)
    LOG.info("Pipeline stage=stt elapsed_ms=%s", stt_ms)
    if not isinstance(transcript, str) or not transcript.strip():
        raise stt.TranscriptionError("No speech was detected. Please try a clearer audio clip.")
    timings = {"stt": stt_ms}
    result = _run_transcript(
        transcript, founder, mode, channel, clients, timings, duration_seconds
    )
    result["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline complete founder_id=%s timings_ms=%s estimated_cost_inr=%.4f",
             _founder_parts(founder)[0], result["timings_ms"], result["estimated_cost_inr"])
    return result


def process_text(transcript, founder, *, clients=None, channel="caller"):
    """Run an existing transcript through facts, records, insight, and TTS."""
    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("Transcript must not be empty.")
    clients = clients or {}
    started = time.perf_counter()
    result = _run_transcript(
        transcript.strip(), founder, "text", channel, clients, {}, 0.0
    )
    result["timings_ms"]["total"] = round((time.perf_counter() - started) * 1000)
    LOG.info("Pipeline complete founder_id=%s timings_ms=%s estimated_cost_inr=%.4f",
             _founder_parts(founder)[0], result["timings_ms"], result["estimated_cost_inr"])
    return result
