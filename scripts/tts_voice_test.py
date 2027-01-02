"""Opt-in live TTS voice comparison for Tamil and Telugu.

Run explicitly with ``python -m scripts.tts_voice_test``. Importing this module
does not make API calls. One explicit run synthesizes six short samples.
"""

import argparse
import base64
from pathlib import Path

from app import paid, tts


SAMPLES = {
    "ta-IN": {
        "text": "வணக்கம். இன்று வணிகம் எப்படி நடந்தது? விற்பனை, செலவு பற்றி அமைதியாகப் பேசலாம்.",
        "voices": (("ishita", 0.9), ("ratan", 1.0), ("ritu", 1.1)),
    },
    "te-IN": {
        "text": "నమస్కారం. ఈ రోజు వ్యాపారం ఎలా జరిగింది? అమ్మకాలు, ఖర్చుల గురించి ప్రశాంతంగా మాట్లాడుకుందాం.",
        "voices": (("neha", 0.9), ("priya", 1.0), ("shubh", 1.1)),
    },
}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate six short, live Sarvam TTS voice samples for listening."
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("samples/tts_voice_test"),
        help="Folder for generated WAV files (default: samples/tts_voice_test)",
    )
    args = parser.parse_args(argv)
    paid.require_live_tests()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    total_cost = 0.0
    print("This explicit run will make 6 live TTS requests using your local .env configuration.")
    for language, sample in SAMPLES.items():
        for speaker, pace in sample["voices"]:
            result = tts.synthesize(
                sample["text"], language_code=language, speaker=speaker, pace=pace
            )
            filename = f"{language}_{speaker}_pace-{pace:.1f}.wav"
            output = args.output_dir / filename
            output.write_bytes(base64.b64decode(result["audio_b64"], validate=True))
            total_cost += result["estimated_cost_inr"]
            print(f"{output}: {speaker}, pace {pace:.1f}, {result['latency_ms']} ms")
    print(f"Saved 6 samples. Estimated total TTS cost: ₹{total_cost:.2f}.")


if __name__ == "__main__":
    main()
