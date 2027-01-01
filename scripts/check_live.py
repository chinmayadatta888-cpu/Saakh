"""Check every live service with one tiny call each. Prints statuses, never keys or headers.

Run: .\\venv\\Scripts\\python.exe -m scripts.check_live [--url http://localhost:8000]
"""

import argparse
import base64
import io
import json
import logging
import math
import os
import re
import struct
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

NAMES = ("SARVAM_API_KEY", "GEMINI_API_KEY", "PHONE_HASH_KEY", "LLM_CHAIN", "GEMINI_MODEL", "BRAIN", "ADVICE_PLANNER_ENABLED",
         "GEMINI_TIMEOUT_SECONDS", "CHAT_FALLBACK_TIMEOUT_SECONDS", "SPEECH_TIMEOUT_SECONDS")
_before = {name for name in NAMES if os.environ.get(name)}

from app import config, failures, gemini, stt, tts  # noqa: E402  (loads settings as the app does)

WEB = Path(__file__).resolve().parent.parent / "web"
GEMINI_TIMEOUT = config.GEMINI_TIMEOUT_SECONDS
NEEDED_ROUTES = ("/api/consent", "/api/transcribe", "/api/converse/stream")


def report(service, ok, status=None, reason="", elapsed=None):
    took = "" if elapsed is None else f"{elapsed * 1000:6.0f} ms"
    print(f"{'OK  ' if ok else 'FAIL'}  {service:<44} HTTP {status or '-':<4} {took:>9}  {reason}")
    return ok


def check(service, call):
    started = time.perf_counter()
    try:
        value, reason = call()
    except Exception as exc:
        _kind, status, reason = failures.classify(exc)
        report(service, False, status, f"{kind}: {reason}", time.perf_counter() - started)
        return None
    report(service, True, 200, reason, time.perf_counter() - started)
    return value


def tone():
    """Half a second of sound, used for STT only when TTS gave no sample."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i / 8))) for i in range(8000)))
    return buffer.getvalue()


def speak():
    result = tts.synthesize("Hello from Saakh.", language_code="en-IN")
    sample = base64.b64decode(result["audio_b64"])
    with wave.open(io.BytesIO(sample), "rb") as audio:
        frames = audio.readframes(audio.getnframes())
    loudest = max(abs(value) for (value,) in struct.iter_unpack("<h", frames)) / 32768
    if loudest < 0.01:
        raise ValueError("The speech service returned silent audio.")
    return sample, f"{result['audio_seconds']} s of audio, loudest sample {loudest:.0%}"


def hear(sample):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "sample.wav"
        path.write_bytes(sample)
        try:
            return stt.transcribe_file(path, "transcribe", language_code="en-IN"), "transcript received"
        except stt.TranscriptionError as exc:
            if exc.status_code is None and "empty transcript" in str(exc):
                return "", "reachable; no words in the sample"
            raise


def think(model):
    if not model.startswith("gemini-"):
        return think_sarvam(model)
    result = gemini.request_interaction(
        {"model": model, "input": "Reply with the word ok.", "store": False,
         "generation_config": gemini.generation_config(model, 256)}, timeout=GEMINI_TIMEOUT)
    text = gemini.output_text(result.get("steps") or [])
    return text or "-", "reply received" if text else f"no text, status={result.get('status')}"


def think_sarvam(model):
    from sarvamai import SarvamAI
    client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    client.chat.completions_v2(
        model=model, messages=[{"role": "user", "content": "Reply with the word ok."}], max_tokens=64,
        request_options={"max_retries": 0, "timeout_in_seconds": config.CHAT_FALLBACK_TIMEOUT_SECONDS})
    return "ok", "reply received"


def check_server(url):
    """The page calls its own origin, so the page's port is always the API's port."""
    absolute = sorted(set(re.findall(r"fetch\(\s*[\"'`](https?://[^\"'`/]+)",
                                     "".join(p.read_text(encoding="utf-8") for p in WEB.glob("*.js")))))
    report("web client API address", not absolute, None,
           f"absolute: {absolute}" if absolute else "relative, so always the port the page was opened on")
    try:
        with urllib.request.urlopen(f"{url}/openapi.json", timeout=5) as response:
            routes = json.load(response)["paths"]
    except (urllib.error.URLError, OSError, ValueError, KeyError) as exc:
        return report(f"server at {url}", False, getattr(exc, "code", None), "no Saakh server is answering on this address")
    missing = [route for route in NEEDED_ROUTES if route not in routes]
    report(f"server at {url}", not missing, 200,
           f"running old code, restart it; missing {missing}" if missing else "has every route the call needs")
    stale = []
    for path in WEB.glob("*.js"):
        with urllib.request.urlopen(f"{url}/web/{path.name}", timeout=5) as response:
            if response.read() != path.read_bytes():
                stale.append(path.name)
    report("web files served", not stale, 200, f"differ from disk: {stale}" if stale else "match this folder")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--no-services", action="store_true", help="Only settings and server; no paid calls")
    parser.add_argument("--models", default="", help="Comma-separated models to try instead of LLM_CHAIN")
    parser.add_argument("--repeat", type=int, default=1, help="Calls per model")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    sys.stdout.reconfigure(encoding="utf-8")
    print("Settings (names only)")
    for name in NAMES:
        source = "process environment (overrides .env)" if name in _before else ".env"
        print(f"  {name:<24} set={str(bool(os.environ.get(name))).lower():<6}"
              f"{'from ' + source if os.environ.get(name) else ''}")
    print(f"  PHONE_HASH_KEY long enough={str(len(os.environ.get('PHONE_HASH_KEY', '').encode()) >= 32).lower()}")
    print("\nServer")
    check_server(args.url.rstrip("/"))
    if args.no_services:
        return
    models = [name.strip() for name in args.models.split(",") if name.strip()]
    print("\nServices")
    if models:
        for model in models * args.repeat:
            check(model, lambda: think(model))
        return
    sample = check(f"Sarvam TTS ({tts.MODEL})", speak)
    check("Sarvam STT (saaras:v4)", lambda: hear(sample or tone()))
    for position, model in enumerate(config.LLM_CHAIN, 1):
        check(f"LLM_CHAIN {position} ({model})", lambda: think(model))


if __name__ == "__main__":
    main()
