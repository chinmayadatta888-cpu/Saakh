"""Localized speech synthesis for Saakh insights."""

import argparse
import base64
import binascii
import io
import logging
import os
import re
import time
import unicodedata
import wave
from pathlib import Path

from app import config
from app.i18n import LANGUAGES, get_language

MODEL = "bulbul:v3"
DEFAULT_SPEAKER = "ishita"
TAMIL_SPEAKERS = ("ishita", "ratan", "ritu")
_BULBUL_V3_SPEAKERS = frozenset((
    "aditya", "ritu", "priya", "neha", "rahul", "pooja", "rohan", "simran",
    "kavya", "amit", "dev", "ishita", "shreya", "ratan", "varun", "manan",
    "sumit", "roopa", "kabir", "aayan", "shubh", "ashutosh", "advait", "anand",
    "tanya", "tarun", "sunny", "mani", "gokul", "vijay", "shruti", "suhani",
    "mohit", "kavitha", "rehan", "soham", "rupali",
))
SPEAKERS_BY_LANGUAGE = {
    "ta-IN": _BULBUL_V3_SPEAKERS,
    "te-IN": _BULBUL_V3_SPEAKERS,
    "en-IN": _BULBUL_V3_SPEAKERS,
}
_VOICE_CONFIG = {
    "ta-IN": ("TTS_SPEAKER_TA", "TTS_PACE_TA"),
    "te-IN": ("TTS_SPEAKER_TE", "TTS_PACE_TE"),
    "en-IN": ("TTS_SPEAKER_EN", "TTS_PACE_EN"),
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
        boundaries = [m.end() for m in re.finditer(r"[.!?।](?=\s|$)|\n", prefix)]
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


def synthesize(text, *, language_code="ta-IN", speaker=None, pace=None, client=None):
    """Return base64 WAV audio and timing metadata in the selected language."""
    language = get_language(language_code)
    speaker_setting, pace_setting = _VOICE_CONFIG[language_code]
    configured_speaker = getattr(config, speaker_setting, language.tts_speaker)
    configured_pace = getattr(config, pace_setting, 0.9)
    explicit_speaker = speaker is not None
    speaker = speaker or configured_speaker
    pace = configured_pace if pace is None else pace
    if speaker not in SPEAKERS_BY_LANGUAGE[language_code]:
        if explicit_speaker:
            raise ValueError("Choose a speaker supported for the selected language.")
        LOG.warning("Configured TTS speaker is unsupported for model=%s language=%s; using language default.",
                    MODEL, language_code)
        speaker = language.tts_speaker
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
            request_options={"max_retries": 0, "timeout_in_seconds": config.SPEECH_TIMEOUT_SECONDS},
        )
        if not response.audios:
            raise ValueError("The speech service returned no audio for a chunk.")
        audios.extend(response.audios or [])
    audio_b64 = _join_wavs(audios)
    elapsed = round((time.perf_counter() - started) * 1000)
    audio_data = base64.b64decode(audio_b64)
    with wave.open(io.BytesIO(audio_data), "rb") as joined:
        audio_seconds = joined.getnframes() / joined.getframerate()
    result = {"audio_b64": audio_b64, "audio_chunks_b64": list(audios),
              "latency_ms": elapsed, "characters": len(prepared),
              "chunks": len(chunks), "audio_chunks_returned": len(audios),
              "speaker": speaker, "language_code": language_code,
              "model": MODEL,
              "audio_seconds": round(audio_seconds, 3),
              "estimated_cost_inr": round(
                  len(prepared) * config.TTS_RUPEES_PER_1000_CHARACTERS / 1000, 6)}
    LOG.info("Speech synthesized in %s ms, %s characters, text_chunks=%s audio_chunks_returned=%s, language %s, speaker %s",
             elapsed, len(prepared), len(chunks), len(audios), language_code, speaker)
    return result


def speak(text, *, language_code="ta-IN", speaker=None, pace=None, client=None):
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
