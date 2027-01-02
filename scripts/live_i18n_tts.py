"""Generate one paid localized speech sample per language; never call live STT."""

import base64
import math
import os
from pathlib import Path

from app import config, paid
from app.i18n import LANGUAGES
from app.insight import template_text
from app.tts import chunk_text, synthesize


SAMPLE_BASIS = {
    "rule": "dues_high",
    "dues": 300,
    "revenue": 2000,
    "share_pct": 15.0,
}
MAX_TOTAL_ESTIMATE_INR = 4.0
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "samples" / "private"


def estimate_request_cost(text):
    chunks = chunk_text(text)
    return sum(max(config.TTS_MINIMUM_CHARGE_INR,
                   math.ceil(len(chunk) * config.TTS_RUPEES_PER_1000_CHARACTERS / 1000))
               for chunk in chunks)


def main():
    paid.require_live_tests()
    if not os.environ.get("SARVAM_API_KEY"):
        raise SystemExit("SARVAM_API_KEY is not configured. Add a rotated key to the private .env file, then rerun.")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    total_estimate = 0.0
    for code in ("ta-IN", "te-IN", "en-IN"):
        text = template_text(SAMPLE_BASIS, code)
        projected = estimate_request_cost(text)
        if total_estimate + projected > MAX_TOTAL_ESTIMATE_INR:
            raise SystemExit("The projected TTS spend exceeds the under-₹5 limit; no request was sent.")
        result = synthesize(text, language_code=code)
        total_estimate += result["estimated_cost_inr"]
        if total_estimate > MAX_TOTAL_ESTIMATE_INR:
            raise SystemExit("The reported estimate exceeded the configured safety cap.")
        path = OUTPUT_DIR / f"phase7-{code}-sample.wav"
        path.write_bytes(base64.b64decode(result["audio_b64"]))
        print(
            f"{code}: {result['latency_ms']} ms, {result['characters']} characters, "
            f"speaker={result['speaker']}, estimated ₹{result['estimated_cost_inr']:.2f}, saved {path}"
        )
    print(f"Estimated total: ₹{total_estimate:.2f} (limit: under ₹5.00). No live STT was called.")


if __name__ == "__main__":
    main()
