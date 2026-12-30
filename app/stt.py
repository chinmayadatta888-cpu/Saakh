"""Transcribe a local audio file with the speech service."""

import logging
import math
import os
import time
import wave
from pathlib import Path

from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from app.i18n import get_language

LOG = logging.getLogger(__name__)


def audio_duration_seconds(path):
    """Read supported media duration for usage reporting; return None if unknown."""
    try:
        with wave.open(str(path), "rb") as audio:
            duration = audio.getnframes() / audio.getframerate()
            if math.isfinite(duration) and duration > 0:
                return duration
    except (OSError, wave.Error, ZeroDivisionError):
        pass
    try:
        from mutagen import File as AudioFile

        media = AudioFile(path)
        duration = float(media.info.length) if media is not None else 0.0
        if math.isfinite(duration) and duration > 0:
            return duration
    except Exception:
        pass
    return None


class TranscriptionError(RuntimeError):
    """The speech service could not transcribe the file."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def transcribe_file(path, mode="codemix", *, language_code="ta-IN", client=None,
                    return_metadata=False):
    """Transcribe with a language hint and log the requested and detected languages."""
    get_language(language_code)
    if mode not in ("codemix", "transcribe"):
        raise ValueError("Choose codemix or transcribe mode.")
    if client is None:
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    audio_seconds = audio_duration_seconds(path)
    started = time.perf_counter()
    try:
        with Path(path).open("rb") as audio:
            response = client.speech_to_text.transcribe(
                file=audio, model="saaras:v4", mode=mode, language_code=language_code,
                request_options={"max_retries": 0, "timeout_in_seconds": 45},
            )
        if not isinstance(response.transcript, str) or not response.transcript.strip():
            raise TranscriptionError("The speech service returned an empty transcript.")
        detected_language = (getattr(response, "language_code", None)
                             or getattr(response, "detected_language_code", None))
        result = {"transcript": response.transcript, "language_code": detected_language,
                  "audio_seconds": audio_seconds}
        return result if return_metadata else response.transcript
    except ApiError as exc:
        messages = {
            402: "Speech transcription needs service credits. Check the service balance.",
            403: "The speech service refused this request. Check service access.",
            400: "The speech service could not read this audio or request. Check the file format.",
        }
        raise TranscriptionError(
            messages.get(exc.status_code, "Speech transcription failed. Please try again."),
            status_code=exc.status_code,
        ) from None
    finally:
        elapsed = round((time.perf_counter() - started) * 1000)
        detected = locals().get("detected_language") or "not-reported"
        LOG.info("Speech transcription finished in %s ms, mode %s, requested_language %s, detected_language %s, audio_seconds=%s",
                 elapsed, mode, language_code, detected,
                 f"{audio_seconds:.3f}" if audio_seconds is not None else "unknown")
