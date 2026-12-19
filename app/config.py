"""Runtime configuration and transparent prototype cost assumptions."""

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
_configured_environment = {
    name: os.environ[name]
    for name in ("SARVAM_API_KEY", "PHONE_HASH_KEY", "ADMIN_TOKEN")
    if os.environ.get(name)
}
load_dotenv(PROJECT_DIR / ".env", override=True)
os.environ.update(_configured_environment)

STT_RUPEES_PER_MINUTE = 0.49
TTS_RUPEES_PER_1000_CHARACTERS = 3.00
LLM_RUPEES_PER_MILLION_INPUT_TOKENS = 10.00
LLM_RUPEES_PER_MILLION_OUTPUT_TOKENS = 25.00
MAX_AUDIO_SECONDS = 30
MAX_AUDIO_BYTES = 15 * 1024 * 1024


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
