"""The daily budget guard, from the gate to what the caller is told. The network is fake."""

import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import httpx

from app import failures, gemini, ledger, main, paid, prices, store
from test_api import ApiHarness
from test_ledger import LedgerCase
from test_support import wav_bytes

WEB = Path(__file__).resolve().parent.parent / "web"


class BudgetTests(LedgerCase):
    def spend(self, rupees):
        ledger.add("tavily", "server", search_calls=rupees / 0.8)

    def nothing_sent(self):
        return self.sarvam(lambda _request: httpx.Response(500))

    def test_default_and_invalid_budgets(self):
        for text, expected in (("", 100), ("250.5", 250.5), ("0", 0), ("-5", 100), ("nan", 100), ("lots", 100)):
            with self.subTest(text), patch.dict(os.environ, {"DAILY_BUDGET_INR": text}):
                self.assertEqual(paid.daily_budget(), expected)

    def test_every_paid_service_stops_at_the_budget_and_free_ones_do_not(self):
        self.spend(99)
        paid.begin("sarvam", "llm_calls")
        self.spend(1)
        for provider in ("sarvam", "gemini", "tavily"):
            with self.subTest(provider), self.assertRaises(paid.PaidCallError) as stopped:
                paid.begin(provider, "llm_calls")
            self.assertEqual(failures.classify(stopped.exception)[0], "budget")
        paid.begin("data.gov.in", "search_calls")
        with self.nothing_sent(), self.assertRaises(paid.PaidCallError):
            self.chat()
        self.assertEqual(self.sent, [])
        with patch.object(ledger, "today", return_value="2099-01-01"):  # The next day starts from zero.
            paid.begin("sarvam", "llm_calls")

    def test_the_caller_is_told_in_every_step_of_a_call(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        previous = main.app.state.mentor_clients
        main.app.state.mentor_clients = {"brain": "agent"}
        self.addCleanup(setattr, main.app.state, "mentor_clients", previous)
        blocked = AssertionError("sent")
        with patch.object(store, "DB_PATH", Path(folder.name) / "s.db"), self.nothing_sent(), \
                patch.dict(os.environ, {"PHONE_HASH_KEY": "budget-tests-" * 4}), \
                patch.object(gemini, "_tracked_open", side_effect=blocked), \
                patch.object(prices, "search_web", side_effect=blocked):
            store.init_db()
            http = ApiHarness(main.app)
            self.addCleanup(http.loop.close)
            token = http.post("/api/consent", json={"channel": "browser", "consent": True,
                                                    "language": "en-IN"}).json()["browser_token"]
            self.spend(100)
            events = [json.loads(line) for line in http.post("/api/converse/stream", json={
                "browser_token": token, "language": "en-IN", "opening": "speech",
                "text": "Should I buy more rice?"}).text.splitlines()]
            heard = http.post("/api/transcribe", data={"browser_token": token, "language": "en-IN"},
                              files={"audio": ("clip.wav", wav_bytes(), "audio/wav")})
        speech = next(event for event in events if event["type"] == "speech_error")
        self.assertEqual(speech["kind"], "budget")
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["turn_debug"]["failure_kind"], "budget")
        self.assertTrue(events[-1]["reply_text"])
        self.assertEqual((heard.status_code, heard.json()["kind"]), (502, "budget"))
        self.assertEqual(self.sent, [])

    def test_the_page_has_a_message_for_every_kind(self):
        script = (WEB / "app.js").read_text(encoding="utf-8")
        strings = json.loads((WEB / "i18n.json").read_text(encoding="utf-8"))
        for kind in failures.KINDS:
            self.assertIn(f"{kind}: \"error_", script)
        for language, texts in strings.items():
            self.assertTrue(texts.get("error_budget"), language)
