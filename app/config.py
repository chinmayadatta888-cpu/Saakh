"""Runtime configuration and transparent prototype cost assumptions."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from app import ledger, paid

PROJECT_DIR = Path(__file__).resolve().parent.parent


def preserved_environment(environment):
    """Keep valid process settings, but never let a short hash key mask .env."""
    configured = {
        name: environment[name]
        for name in (
            "SARVAM_API_KEY", "PHONE_HASH_KEY", "ADVICE_PLANNER_ENABLED",
            "GEMINI_API_KEY", "LLM_CHAIN", "BRAIN", "PUBLIC_BASE_URL",
            "GEMINI_TIMEOUT_SECONDS", "CHAT_FALLBACK_TIMEOUT_SECONDS", "SPEECH_TIMEOUT_SECONDS",
            "TTS_SPEAKER_TA", "TTS_SPEAKER_TE", "TTS_SPEAKER_EN",
            "TTS_PACE_TA", "TTS_PACE_TE", "TTS_PACE_EN",
            "TAVILY_API_KEY", "DATA_GOV_IN_API_KEY", "DAILY_BUDGET_INR", "USAGE_LEDGER_PATH",
            "PHONE_PIN_LOGIN", "CARD_EXPIRY_DAYS",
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
_live_tests = os.environ.get("ALLOW_LIVE_TESTS")
load_dotenv(PROJECT_DIR / ".env", override=True)
# Live tests are allowed per shell only. A forgotten line in .env must not leave them on.
os.environ.pop("ALLOW_LIVE_TESTS", None)
if _live_tests is not None:
    os.environ["ALLOW_LIVE_TESTS"] = _live_tests
paid.warn()
os.environ.update(_configured_environment)

# Approximate public pay-as-you-go rates, kept in config/usage_rates.json and not verified against a bill.
_sarvam_rates, _gemini_rates = (ledger.RATES["rates"][name] for name in ("sarvam", "gemini"))
STT_RUPEES_PER_MINUTE = _sarvam_rates["stt_seconds"]["rupees"]
TTS_RUPEES_PER_1000_CHARACTERS = _sarvam_rates["tts_characters"]["rupees"]  # Bulbul v3, used by app.tts.MODEL
LLM_RUPEES_PER_MILLION_CACHED_INPUT_TOKENS = _sarvam_rates["cached_input_tokens"]["rupees"]
LLM_RUPEES_PER_MILLION_INPUT_TOKENS = _sarvam_rates["input_tokens"]["rupees"]
LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS = _sarvam_rates["output_tokens"]["rupees"]
ADVICE_PLANNER_ENABLED = os.environ.get("ADVICE_PLANNER_ENABLED", "false").strip().casefold() in {
    "1", "true", "yes", "on",
}
# Off in the prototype: a persona is known only by the id in its browser. On: callers are also known by
# their phone number, and a PIN protects deleting and sharing.
PHONE_PIN_LOGIN = os.environ.get("PHONE_PIN_LOGIN", "false").strip().casefold() in {"1", "true", "yes", "on"}


def brain(environment):
    """agent, or legacy for the previous pipeline. Empty or unknown means agent."""
    value = environment.get("BRAIN", "").strip().casefold()
    if value and value not in {"agent", "legacy"}:
        logging.getLogger(__name__).warning("Ignoring invalid BRAIN; using agent. It must be agent or legacy.")
    return value if value == "legacy" else "agent"


def missing_settings(environment):
    """(whether calls need it, what to do) for each key that is not set. Names only, never values."""
    found = []
    if len(environment.get("PHONE_HASH_KEY", "").encode("utf-8")) < 32:
        found.append((True, "PHONE_HASH_KEY is missing or shorter than 32 characters, so no call can start. Make one with "
                            "python -c \"import secrets; print(secrets.token_hex(32))\" and put it in .env."))
    for name, needed, without in (
            ("SARVAM_API_KEY", True, "so Saakh cannot hear or speak. Put it in .env. The offline demo at /?demo=pushback works without it."),
            ("GEMINI_API_KEY", False, "so there is no second model if Sarvam's fails. Calls still work."),
            ("TAVILY_API_KEY", False, "so market prices are only a guess, and are labelled as one. Calls still work.")):
        if not environment.get(name, "").strip():
            found.append((needed, f"{name} is missing, {without}"))
    return found


BRAIN = brain(os.environ)
# Sarvam answers in under a second. These Gemini models answered every scripts.check_live call on 2027-01-02.
DEFAULT_LLM_CHAIN = ("sarvam-105b-conversations", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite")


def llm_chain(environment):
    """Models to try in order: LLM_CHAIN, or the default."""
    names = [name.strip() for name in environment.get("LLM_CHAIN", "").split(",") if name.strip()]
    chain = tuple(dict.fromkeys(name for name in names if name.startswith(("gemini-", "sarvam-"))))
    if len(chain) < len(set(names)):
        logging.getLogger(__name__).warning("Ignoring LLM_CHAIN names that are not gemini- or sarvam- models.")
    return chain or DEFAULT_LLM_CHAIN


LLM_CHAIN = llm_chain(os.environ)
GEMINI_MODEL = next((name for name in (*LLM_CHAIN, *DEFAULT_LLM_CHAIN) if name.startswith("gemini-")))
GEMINI_INPUT_INR_PER_MILLION = _gemini_rates["input_tokens"]["rupees"]
GEMINI_OUTPUT_INR_PER_MILLION = _gemini_rates["output_tokens"]["rupees"]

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
GEMINI_TIMEOUT_SECONDS = _seconds("GEMINI_TIMEOUT_SECONDS", 5)
CHAT_FALLBACK_TIMEOUT_SECONDS = _seconds("CHAT_FALLBACK_TIMEOUT_SECONDS", 5)
SPEECH_TIMEOUT_SECONDS = _seconds("SPEECH_TIMEOUT_SECONDS", 15)


def _card_days(default=30):
    raw = os.environ.get("CARD_EXPIRY_DAYS", "").strip()
    if not raw:
        return default
    if raw.isdecimal() and 1 <= int(raw) <= 365:
        return int(raw)
    logging.getLogger(__name__).warning("Ignoring invalid CARD_EXPIRY_DAYS; using %s days.", default)
    return default


CARD_EXPIRY_DAYS = _card_days()  # How long the link of a private card works.
MAX_AUDIO_SECONDS = 30
MAX_AUDIO_BYTES = 15 * 1024 * 1024


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # httpx logs full addresses, and data.gov.in takes its key in the address.
    logging.getLogger("httpx").setLevel(logging.WARNING)
