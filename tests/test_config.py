import asyncio
import unittest
from pathlib import Path
from unittest.mock import patch

from app import main
from app.config import ADVICE_PLANNER_ENABLED, brain, missing_settings, preserved_environment


class PreservedEnvironmentTests(unittest.TestCase):
    def test_live_advice_planner_is_disabled_under_pytest(self):
        self.assertFalse(ADVICE_PLANNER_ENABLED)

    def test_an_empty_or_wrong_brain_does_not_stop_the_app(self):
        self.assertEqual([brain({}), brain({"BRAIN": ""}), brain({"BRAIN": " Legacy "})], ["agent", "agent", "legacy"])
        with self.assertLogs("app.config", "WARNING"):
            self.assertEqual(brain({"BRAIN": "other"}), "agent")

    def test_missing_keys_are_named_and_values_are_never_shown(self):
        found = missing_settings({"PHONE_HASH_KEY": "short-private-value"})
        self.assertEqual([(needed, line.split()[0]) for needed, line in found],
                         [(True, "PHONE_HASH_KEY"), (True, "SARVAM_API_KEY"), (False, "GEMINI_API_KEY"), (False, "TAVILY_API_KEY")])
        self.assertNotIn("short-private-value", str(found))
        self.assertEqual(missing_settings({"PHONE_HASH_KEY": "x" * 32, "SARVAM_API_KEY": "a", "GEMINI_API_KEY": "b", "TAVILY_API_KEY": "c"}), [])

    def test_short_process_hash_key_does_not_override_local_settings(self):
        configured = preserved_environment({
            "PHONE_HASH_KEY": "short",
            "SARVAM_API_KEY": "a-test-value",
        })
        self.assertNotIn("PHONE_HASH_KEY", configured)
        self.assertEqual(configured["SARVAM_API_KEY"], "a-test-value")

    def test_valid_process_hash_key_is_preserved(self):
        key = "x" * 32
        configured = preserved_environment({"PHONE_HASH_KEY": key})
        self.assertEqual(configured["PHONE_HASH_KEY"], key)

    def test_startup_warns_when_conversational_planner_is_disabled(self):
        async def start_and_stop():
            async with main.lifespan(main.app):
                pass

        with patch.object(main.store, "init_db"):
            with self.assertLogs("app.main", level="WARNING") as logs:
                asyncio.run(start_and_stop())
        self.assertTrue(any(
            "ADVICE_PLANNER_ENABLED=false" in line and "offline conversation templates" in line
            for line in logs.output
        ))

    def test_example_env_keeps_planner_off_by_default_with_on_instructions(self):
        example = (Path(__file__).resolve().parents[1] / ".env.example").read_text(encoding="utf-8")
        self.assertIn("ADVICE_PLANNER_ENABLED=false", example)
        self.assertIn("Set true", example)
        for name in (
            "TTS_SPEAKER_TA", "TTS_SPEAKER_TE", "TTS_SPEAKER_EN",
            "TTS_PACE_TA", "TTS_PACE_TE", "TTS_PACE_EN",
        ):
            self.assertIn(name + "=", example)


if __name__ == "__main__":
    unittest.main()
