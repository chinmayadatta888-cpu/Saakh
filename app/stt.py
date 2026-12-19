"""Transcribe a local audio file with the speech service."""

import logging
import os
import time
from pathlib import Path

from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

LOG = logging.getLogger(__name__)


class TranscriptionError(RuntimeError):
    """The speech service could not transcribe the file."""

    def __init__(self, message, *, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def transcribe_file(path, mode="codemix", *, client=None):
    """Return a transcript from a local audio file and log elapsed time."""
    if mode not in ("codemix", "transcribe"):
        raise ValueError("Choose codemix or transcribe mode.")
    if client is None:
        client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
    started = time.perf_counter()
    try:
        with Path(path).open("rb") as audio:
            response = client.speech_to_text.transcribe(
                file=audio, model="saaras:v4", mode=mode,
                request_options={"max_retries": 0, "timeout_in_seconds": 45},
            )
        if not isinstance(response.transcript, str) or not response.transcript.strip():
            raise TranscriptionError("The speech service returned an empty transcript.")
        return response.transcript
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
        LOG.info("Speech transcription finished in %s ms, mode %s", elapsed, mode)
