"""Run one approved live audio turn, then remove its temporary test profile."""

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from app import identity, paid, pipeline, store, stt
from app.config import (
    LLM_RUPEES_PER_MILLION_INPUT_TOKENS,
    LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS,
    MAX_AUDIO_SECONDS,
    STT_RUPEES_PER_MINUTE,
    TTS_RUPEES_PER_1000_CHARACTERS,
)
from app.extract import ExtractionError

BUDGET_RUPEES = 5.00
MAX_INPUT_TOKENS_PER_ATTEMPT = 128_000
MAX_OUTPUT_TOKENS_PER_ATTEMPT = 2_048
MAX_EXTRACTION_ATTEMPTS = 2
MAX_TEMPLATE_CHARACTERS = 600


def maximum_cost(duration_seconds):
    stt_cost = duration_seconds / 60 * STT_RUPEES_PER_MINUTE
    extraction_cost = MAX_EXTRACTION_ATTEMPTS * (
        MAX_INPUT_TOKENS_PER_ATTEMPT * LLM_RUPEES_PER_MILLION_INPUT_TOKENS
        + MAX_OUTPUT_TOKENS_PER_ATTEMPT * LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS
    ) / 1_000_000
    tts_cost = MAX_TEMPLATE_CHARACTERS * TTS_RUPEES_PER_1000_CHARACTERS / 1000
    return stt_cost + extraction_cost + tts_cost


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True, help="Existing local audio clip")
    parser.add_argument("--check-only", action="store_true", help="Check clip duration and worst-case estimate without API calls")
    parser.add_argument("--mode", choices=("codemix", "transcribe"), default="codemix")
    args = parser.parse_args(argv)

    audio_path = Path(args.audio).expanduser().resolve()
    if not audio_path.is_file():
        parser.error("The selected audio clip was not found.")
    duration = pipeline.audio_duration_seconds(audio_path)
    if duration >= MAX_AUDIO_SECONDS:
        parser.error("Choose a clip shorter than 30 seconds. No service call was made.")
    ceiling = maximum_cost(duration)
    if ceiling >= BUDGET_RUPEES:
        parser.error("The clip's worst-case estimated cost exceeds the five-rupee limit.")
    if args.check_only:
        print(json.dumps({
            "duration_seconds": round(duration, 3),
            "worst_case_estimated_cost_inr": round(ceiling, 4),
            "budget_inr": BUDGET_RUPEES,
            "live_call_made": False,
        }, indent=2))
        return 0
    paid.require_live_tests()
    if not os.environ.get("SARVAM_API_KEY"):
        print("SARVAM_API_KEY is not configured. No live call was made.", file=sys.stderr)
        return 2

    # The temporary consented test identity uses a process-only key and is
    # deleted after the call. This does not replace the owner's saved key.
    os.environ["PHONE_HASH_KEY"] = secrets.token_hex(32)
    store.init_db()
    founder = identity.identify_or_create(
        "browser",
        browser_token=identity.new_browser_token(),
        consent=True,
        display_name="Temporary live test",
    )
    try:
        result = pipeline.process_audio(audio_path, founder, mode=args.mode)
        print(json.dumps({
            "duration_seconds": round(duration, 3),
            "timings_ms": result["timings_ms"],
            "estimated_cost_inr": result["estimated_cost_inr"],
            "estimated_cost_breakdown": result["estimated_cost_breakdown"],
            "insight_rule": result["insight"]["rule"],
            "saved_entry_count": result["saved_entry_count"],
            "budget_inr": BUDGET_RUPEES,
        }, indent=2, ensure_ascii=False))
        return 0
    except stt.TranscriptionError as exc:
        status = f" Service status: {exc.status_code}." if exc.status_code else ""
        print(f"Speech step failed.{status} No transcript or provider response was printed.", file=sys.stderr)
        return 1
    except ExtractionError:
        print("Extraction failed after its single retry. No provider response was printed.", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Live turn failed with {type(exc).__name__}. No exception text was printed.", file=sys.stderr)
        return 1
    finally:
        store.delete_founder(founder["id"])


if __name__ == "__main__":
    raise SystemExit(main())
