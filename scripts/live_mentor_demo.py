"""Six live TTS calls for a synthetic mentor dialogue; extraction and STT are faked."""

import argparse
import base64
import io
import json
import math
import os
import sys
import tempfile
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import mentor, paid, store, tts

BUDGET_INR = 10.0
LANGUAGES = ("ta-IN", "te-IN", "en-IN")
SYNTHETIC_FACTS = {
    "sold": [{"item": "tea", "quantity": 2, "unit_price": 20}],
    "spent": [], "owed_to_me": [], "dues_paid": [],
}
TRANSCRIPTS = {
    "ta-IN": "இன்று இரண்டு தேநீர் விற்றேன்.",
    "te-IN": "ఈరోజు రెండు టీలు అమ్మాను.",
    "en-IN": "I sold two cups of tea today.",
}


def _wav_bytes():
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 16000)
    return output.getvalue()


def _estimated_request_cost(text):
    return sum(max(tts.TTS_MINIMUM_CHARGE_INR,
                   math.ceil(len(chunk) * tts.TTS_RUPEES_PER_1000_CHARACTERS / 1000))
               for chunk in tts.chunk_text(tts.format_numbers(text)))


def _fake_clients(language):
    fake_audio = base64.b64encode(_wav_bytes()).decode("ascii")
    stt_client = SimpleNamespace(speech_to_text=SimpleNamespace(
        transcribe=Mock(return_value=SimpleNamespace(
            transcript=TRANSCRIPTS[language], language_code=language,
        )),
    ))
    extraction_response = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
        content=json.dumps(SYNTHETIC_FACTS, ensure_ascii=False),
    ))])
    extract_client = SimpleNamespace(chat=SimpleNamespace(
        completions=Mock(return_value=extraction_response),
    ))
    tts_client = SimpleNamespace(text_to_speech=SimpleNamespace(
        convert=Mock(return_value=SimpleNamespace(audios=[fake_audio])),
    ))
    return {"stt": stt_client, "extract": extract_client, "tts": tts_client}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="run the synthetic conversation with fake TTS and make no live requests")
    parser.add_argument("--key-rotated", action="store_true",
                        help="confirm the exposed old key was revoked and the private local key replaced")
    args = parser.parse_args()
    if not args.dry_run and not args.key_rotated:
        raise SystemExit("Stopped before live requests. Revoke the old key, replace it privately, then pass --key-rotated.")
    if not args.dry_run and not os.environ.get("SARVAM_API_KEY"):
        raise SystemExit("No private speech-service key is configured. Set it in the local environment, then retry.")

    if not args.dry_run:
        paid.require_live_tests()
    spent_estimate = 0.0
    with tempfile.TemporaryDirectory(prefix="saakh-mentor-live-") as directory:
        temp = Path(directory)
        db_patch = patch.object(store, "DB_PATH", temp / "live.db")
        db_patch.start()
        try:
            store.init_db()
            audio_path = temp / "fake-stt.wav"
            audio_path.write_bytes(_wav_bytes())
            for language in LANGUAGES:
                founder_id = store.get_or_create_founder("synthetic-" + language, "Synthetic", is_demo=True)
                founder = store.get_founder(founder_id)
                clients = _fake_clients(language)
                greeting = mentor.converse(founder, language=language, text="", clients=clients)
                readback = mentor.converse(founder, session_id=greeting["session_id"],
                                           language=language, audio_path=audio_path,
                                           mode="transcribe" if language == "en-IN" else "codemix",
                                           clients=clients)
                if readback["stage"] != "CONFIRM" or not readback.get("facts_pending"):
                    raise RuntimeError("The synthetic pending-read-back scenario did not reach confirmation.")
                for reply in (greeting, readback):
                    text = reply["reply_text"]
                    estimate = _estimated_request_cost(text)
                    if spent_estimate + estimate >= BUDGET_INR:
                        raise SystemExit("Stopped before the next TTS request to keep estimated live spend below ₹10.")
                    if args.dry_run:
                        live = {"latency_ms": 0, "estimated_cost_inr": estimate}
                    else:
                        live = tts.synthesize(text, language_code=language)
                    spent_estimate += live["estimated_cost_inr"]
                    print(f"{language} {reply['stage']}: {text}")
                    mode = "fake TTS" if args.dry_run else "live TTS"
                    timings = {key: value for key, value in reply["timings_ms"].items()
                               if key not in {"tts", "total"}}
                    timings[mode.replace(" ", "_") + "_ms"] = live["latency_ms"]
                    print(f"  timings_ms={timings}; estimated ₹{live['estimated_cost_inr']:.2f}")
            if spent_estimate >= BUDGET_INR:
                raise SystemExit("The live estimate reached the ₹10 cap; stop and review the billable usage.")
            label = "offline estimate; no live requests" if args.dry_run else "six live TTS replies"
            print(f"TOTAL: {label}; estimated spend ₹{spent_estimate:.2f} (cap: below ₹10).")
            print("STT: fake local transcript. Extraction: synthetic JSON. No pending facts were confirmed or saved.")
        except Exception as exc:
            raise SystemExit(f"Live check stopped ({type(exc).__name__}); no exception details were printed.") from None
        finally:
            db_patch.stop()


if __name__ == "__main__":
    main()
