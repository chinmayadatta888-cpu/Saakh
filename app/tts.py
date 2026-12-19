"""Localized speech synthesis for Saakh insights."""

import argparse
import base64
import binascii
import io
import logging
import math
import os
import re
import time
import unicodedata
import wave
from pathlib import Path

from app.i18n import LANGUAGES, get_language
from app.config import TTS_MINIMUM_CHARGE_INR, TTS_RUPEES_PER_1000_CHARACTERS

MODEL = "bulbul:v3"
DEFAULT_SPEAKER = "ishita"
TAMIL_SPEAKERS = ("ishita", "ratan", "ritu")
SPEAKERS_BY_LANGUAGE = {
    "ta-IN": frozenset(("ishita", "ratan", "ritu", "rohan")),
    "te-IN": frozenset(("neha", "priya", "shubh", "ratan")),
    "en-IN": frozenset(("ishita", "ratan")),
}
MAX_CHARACTERS = 2500
LOG = logging.getLogger(__name__)
_LONG_NUMBER = re.compile(r"(?<![\w.,])\d{5,}(?!\d|,\d)")


def _group_number(match):
    digits = match.group()
    if digits.startswith("0"):
        return digits
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.append(head[-2:])
        head = head[:-2]
    return ",".join([*reversed(groups), tail])


def format_numbers(text):
    """Group unformatted long numbers using the Indian numbering system."""
    return _LONG_NUMBER.sub(_group_number, text)


def chunk_text(text, limit=MAX_CHARACTERS):
    """Split at sentence or word boundaries whenever possible."""
    if limit < 1:
        raise ValueError("The character limit must be positive.")
    remaining = text.strip()
    chunks = []
    while len(remaining) > limit:
        prefix = remaining[:limit]
        boundaries = [m.end() for m in re.finditer(r"[.!?।](?=\s)|\n", prefix)]
        cut = boundaries[-1] if boundaries else prefix.rfind(" ")
        if cut <= 0:
            cut = limit
            while cut > 1 and unicodedata.category(remaining[cut]).startswith("M"):
                cut -= 1
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def _join_wavs(encoded_audios):
    if not encoded_audios:
        raise ValueError("The speech service returned no audio.")
    params = None
    frames = []
    for encoded in encoded_audios:
        try:
            data = base64.b64decode(encoded, validate=True)
            with wave.open(io.BytesIO(data), "rb") as source:
                current = (source.getnchannels(), source.getsampwidth(), source.getframerate(),
                           source.getcomptype(), source.getcompname())
                if params is None:
                    params = current
                if current != params or current[3] != "NONE":
                    raise ValueError("The speech service returned incompatible WAV audio.")
                frames.append(source.readframes(source.getnframes()))
        except (binascii.Error, wave.Error, EOFError, TypeError) as exc:
            raise ValueError("The speech service returned invalid WAV audio.") from exc
    if not any(frames):
        raise ValueError("The speech service returned empty WAV audio.")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(params[0])
        output.setsampwidth(params[1])
        output.setframerate(params[2])
        output.writeframes(b"".join(frames))
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def synthesize(text, *, language_code="ta-IN", speaker=None, pace=0.9, client=None):
    """Return base64 WAV audio and timing metadata in the selected language."""
    language = get_language(language_code)
    speaker = speaker or language.tts_speaker
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Speech text is required.")
    if speaker not in SPEAKERS_BY_LANGUAGE[language_code]:
        raise ValueError("Choose a speaker supported for the selected language.")
    if not 0.5 <= pace <= 2.0:
        raise ValueError("Pace must be between 0.5 and 2.0.")
    prepared = format_numbers(text.strip())
    chunks = chunk_text(prepared)
    if client is None:
        from sarvamai import SarvamAI
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    started = time.perf_counter()
    audios = []
    for chunk in chunks:
        response = client.text_to_speech.convert(
            text=chunk, language_code=language_code, model=MODEL, speaker=speaker,
            pace=pace, output_audio_codec="wav", speech_sample_rate=22050,
            enable_preprocessing=True,
            request_options={"max_retries": 0, "timeout_in_seconds": 45},
        )
        if not response.audios:
            raise ValueError("The speech service returned no audio for a chunk.")
        audios.extend(response.audios or [])
    audio_b64 = _join_wavs(audios)
    elapsed = round((time.perf_counter() - started) * 1000)
    result = {"audio_b64": audio_b64, "latency_ms": elapsed, "characters": len(prepared),
              "chunks": len(chunks), "speaker": speaker, "language_code": language_code,
              "model": MODEL,
              "estimated_cost_inr": round(sum(
                  max(TTS_MINIMUM_CHARGE_INR,
                      math.ceil(len(chunk) * TTS_RUPEES_PER_1000_CHARACTERS / 1000))
                  for chunk in chunks
              ), 2)}
    LOG.info("Speech synthesized in %s ms, %s characters, %s chunks, language %s, speaker %s",
             elapsed, len(prepared), len(chunks), language_code, speaker)
    return result


def speak(text, *, language_code="ta-IN", speaker=None, pace=0.9, client=None):
    """Return a base64-encoded WAV, as required by the turn pipeline."""
    return synthesize(text, language_code=language_code, speaker=speaker,
                      pace=pace, client=client)["audio_b64"]


def main():
    parser = argparse.ArgumentParser(description="Synthesize Tamil text to a WAV file.")
    parser.add_argument("--text", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--language", choices=LANGUAGES, default="ta-IN")
    parser.add_argument("--speaker")
    args = parser.parse_args()
    result = synthesize(args.text, language_code=args.language, speaker=args.speaker)
    args.output.write_bytes(base64.b64decode(result["audio_b64"]))
    print(f"Saved WAV. {result['latency_ms']} ms, {result['characters']} characters, "
          f"{result['chunks']} chunks, speaker {result['speaker']}.")


if __name__ == "__main__":
    main()
