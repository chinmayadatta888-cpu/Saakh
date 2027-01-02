"""The gate in front of paid services. Nothing here contacts one."""

import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from unittest import TestCase
from unittest.mock import patch

from app import failures, gemini, paid, prices, providers, sarvam, tts

PROJECT = Path(__file__).resolve().parent.parent
LIVE_SCRIPTS = {  # Each with the arguments that used to start paid calls at once.
    "check_live": [], "live_agent": [], "live_i18n_tts": [], "live_mentor_demo": ["--key-rotated"],
    "live_pushback": ["--run-live"], "probe_gemini": ["--run-live"], "tts_voice_test": [],
    "run_golden_suite": ["--system", "advice"], "measure_latency": ["--audio", "none.wav"],
}


def environment(**changes):
    return patch.dict(os.environ, {"SARVAM_API_KEY": "synthetic", "GEMINI_API_KEY": "synthetic",
                                   "TAVILY_API_KEY": "synthetic", "DATA_GOV_IN_API_KEY": "synthetic", **changes})


class GateTests(TestCase):
    def setUp(self):
        clean = environment()
        clean.start()
        self.addCleanup(clean.stop)
        os.environ.pop("ALLOW_LIVE_TESTS", None)
        sarvam._client.cache_clear()
        self.addCleanup(sarvam._client.cache_clear)

    def test_every_provider_is_blocked_by_default(self):
        ask = {"model": "x", "messages": [{"role": "user", "content": "hi"}]}
        for name, call in {
            "speech": lambda: tts.synthesize("Hello.", language_code="en-IN"),
            "sarvam": lambda: sarvam.client().chat.completions_v2(**ask),
            "gemini": lambda: gemini.request_interaction({"model": "x"}),
            "tavily": lambda: prices.search_web("rice"),
            "mandi": lambda: prices.search_mandi("rice", "India"),
        }.items():
            with self.subTest(name), self.assertRaises(paid.PaidCallError) as stopped:
                call()
            self.assertEqual(failures.classify(stopped.exception)[0], "blocked")

    def test_a_blocked_call_does_not_count_against_the_provider(self):
        breaker = providers.Breaker()
        payload = {"system_instruction": "x", "input": [], "tools": [], "generation_config": {"max_output_tokens": 9}}
        with patch.object(providers, "breaker", breaker), patch.object(breaker, "record") as record, \
                self.assertRaises(gemini.GeminiError) as stopped:
            providers.Chain().request(payload)
        record.assert_not_called()
        self.assertEqual(failures.classify(stopped.exception)[0], "blocked")

    def test_only_the_exact_switch_allows_live_tests(self):
        for value, allowed in (("1", True), ("0", False), ("true", False), ("", False)):
            with self.subTest(value), patch.dict(os.environ, {"ALLOW_LIVE_TESTS": value}):
                self.assertEqual(paid.live_tests_allowed(), allowed)

    def test_the_server_counts_only_outside_a_test_run(self):
        self.addCleanup(paid.stop_server)
        self.assertFalse(paid.start_server())
        modules = {name: module for name, module in sys.modules.items() if name != "pytest"}
        with patch.object(paid.sys, "modules", modules):
            self.assertTrue(paid.start_server())
            paid.begin("sarvam", "llm_calls")
            with patch.dict(os.environ, {"ALLOW_LIVE_TESTS": "0"}):
                self.assertFalse(paid.start_server())

    def test_tests_cannot_reach_the_internet_at_all(self):
        with socket.socket() as plain, self.assertRaises(AssertionError):
            plain.connect(("203.0.113.1", 443))

    def test_no_code_goes_around_the_gate(self):
        allowed = {"SarvamAI(": {"app/sarvam.py"}, "api.sarvam.ai": {"scripts/run_bakeoff.py"},
                   "generativelanguage.googleapis.com": {"app/gemini.py", "scripts/run_bakeoff.py"},
                   "api.tavily.com": {"app/prices.py"}, "api.data.gov.in": {"app/prices.py"}}
        for path in [*PROJECT.glob("app/*.py"), *PROJECT.glob("scripts/*.py")]:
            source, name = path.read_text(encoding="utf-8"), path.relative_to(PROJECT).as_posix()
            for text, files in allowed.items():
                if text in source:
                    self.assertIn(name, files, f"{name} uses {text} directly; go through the guarded client.")

    def test_every_live_script_stops_before_working(self):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        running = {name: subprocess.Popen([sys.executable, "-m", f"scripts.{name}", *arguments], cwd=PROJECT, env=env,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
                   for name, arguments in LIVE_SCRIPTS.items()}
        for name, process in running.items():
            _out, error = process.communicate(timeout=60)
            with self.subTest(name):
                self.assertEqual(process.returncode, 1, error[-500:])
                self.assertIn("No call was made", error)

    def test_the_warning_is_loud_when_live_tests_are_on(self):
        for value, loud in (("1", True), (None, False)):
            env = {name: text for name, text in os.environ.items() if name != "ALLOW_LIVE_TESTS"}
            result = subprocess.run([sys.executable, "-c", "import app.config"], cwd=PROJECT, capture_output=True,
                                    text=True, env={**env, **({"ALLOW_LIVE_TESTS": value} if value else {})})
            self.assertEqual("REAL, PAID calls" in result.stderr, loud)

    def test_the_switch_is_not_read_from_the_env_file(self):
        source = (PROJECT / "app" / "config.py").read_text(encoding="utf-8")
        self.assertRegex(source, re.compile(r'load_dotenv\(.*?os\.environ\.pop\("ALLOW_LIVE_TESTS"', re.S))
