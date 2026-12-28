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
        for name in ("SARVAM_API_KEY", "PHONE_HASH_KEY", "ADMIN_TOKEN", "ADVICE_PLANNER_ENABLED")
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

STT_RUPEES_PER_MINUTE = 0.49
TTS_RUPEES_PER_1000_CHARACTERS = 3.00
TTS_MINIMUM_CHARGE_INR = 1.00
LLM_RUPEES_PER_MILLION_INPUT_TOKENS = 10.00
LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS = 25.00
ADVICE_PLANNER_ENABLED = os.environ.get("ADVICE_PLANNER_ENABLED", "false").strip().casefold() in {
    "1", "true", "yes", "on",
}
MAX_AUDIO_SECONDS = 30
MAX_AUDIO_BYTES = 15 * 1024 * 1024


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
