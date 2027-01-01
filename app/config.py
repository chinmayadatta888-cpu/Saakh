"""Runtime configuration and transparent prototype cost assumptions."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent


def preserved_environment(environment):
    """Keep valid process settings, but never let a short hash key mask .env."""
    configured = {
        name: environment[name]
        for name in (
            "SARVAM_API_KEY", "PHONE_HASH_KEY", "ADMIN_TOKEN", "ADVICE_PLANNER_ENABLED",
            "GEMINI_API_KEY", "GEMINI_MODEL", "BRAIN", "PUBLIC_BASE_URL",
            "TTS_SPEAKER_TA", "TTS_SPEAKER_TE", "TTS_SPEAKER_EN",
            "TTS_PACE_TA", "TTS_PACE_TE", "TTS_PACE_EN",
        )
        if environment.get(name)
    }
    phone_key = configured.get("PHONE_HASH_KEY")
    if phone_key and len(phone_key.encode("utf-8")) < 32:
        configured.pop("PHONE_HASH_KEY")
    return configured


_configured_environment = preserved_environment(os.environ)
if os.environ.get("PHONE_HASH_KEY") and "PHONE_HASH_KEY" not in _configured_environment:
    os.environ.pop("PHONE_HASH_KEY", None)
load_dotenv(PROJECT_DIR / ".env", override=True)
os.environ.update(_configured_environment)

# Approximate public pay-as-you-go rates, checked against Sarvam pricing docs
# on 2026-12-29. Actual dashboard credits can differ by plan and billing rules.
STT_RUPEES_PER_MINUTE = 0.49
TTS_RUPEES_PER_1000_CHARACTERS = 3.00  # Bulbul v3, used by app.tts.MODEL
LLM_RUPEES_PER_MILLION_CACHED_INPUT_TOKENS = 0.25
LLM_RUPEES_PER_MILLION_INPUT_TOKENS = 10.00
LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS = 25.00
ADVICE_PLANNER_ENABLED = os.environ.get("ADVICE_PLANNER_ENABLED", "false").strip().casefold() in {
    "1", "true", "yes", "on",
}
BRAIN = os.environ.get("BRAIN", "agent").strip().casefold()
if BRAIN not in {"agent", "legacy"}:
    raise ValueError("BRAIN must be agent or legacy.")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
# Conservative paid-tier estimates using ₹100/USD and the published January 2027 rates.
GEMINI_INPUT_INR_PER_MILLION = 150.0
GEMINI_OUTPUT_INR_PER_MILLION = 750.0

TTS_SPEAKER_TA = os.environ.get("TTS_SPEAKER_TA", "ishita").strip() or "ishita"
TTS_SPEAKER_TE = os.environ.get("TTS_SPEAKER_TE", "neha").strip() or "neha"
TTS_SPEAKER_EN = os.environ.get("TTS_SPEAKER_EN", "ratan").strip() or "ratan"


def _tts_pace(name, default=0.9):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        pace = float(raw)
    except ValueError:
        logging.getLogger(__name__).warning("Ignoring invalid %s; using safe default.", name)
        return default
    if not 0.5 <= pace <= 2.0:
        logging.getLogger(__name__).warning("Ignoring out-of-range %s; using safe default.", name)
        return default
    return pace


TTS_PACE_TA = _tts_pace("TTS_PACE_TA")
TTS_PACE_TE = _tts_pace("TTS_PACE_TE")
TTS_PACE_EN = _tts_pace("TTS_PACE_EN")


def _seconds(name, default):
    try:
        value = float(os.environ.get(name, "") or default)
    except ValueError:
        value = 0
    if 1 <= value <= 120:
        return value
    logging.getLogger(__name__).warning("Ignoring invalid %s; using %s seconds.", name, default)
    return default


# A caller is waiting on the line, so a stalled provider must fail while an answer is still useful.
GEMINI_TIMEOUT_SECONDS = _seconds("GEMINI_TIMEOUT_SECONDS", 8)
CHAT_FALLBACK_TIMEOUT_SECONDS = _seconds("CHAT_FALLBACK_TIMEOUT_SECONDS", 12)
SPEECH_TIMEOUT_SECONDS = _seconds("SPEECH_TIMEOUT_SECONDS", 15)
MAX_AUDIO_SECONDS = 30
MAX_AUDIO_BYTES = 15 * 1024 * 1024


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
