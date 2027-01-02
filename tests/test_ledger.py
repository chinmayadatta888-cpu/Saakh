"""The usage ledger and its report. Replies are synthetic and nothing leaves the computer."""

import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from unittest import TestCase
from unittest.mock import patch

import httpx
from sarvamai import SarvamAI

from app import gemini, ledger, paid, prices, sarvam, stt, tts
from scripts import usage_report
from tests.test_tts import wav_b64

SECRET, WORDS = "sk-synthetic-key", "A very private sentence"


class LedgerCase(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "usage.db"
        env = patch.dict(os.environ, {"USAGE_LEDGER_PATH": str(self.file), "SARVAM_API_KEY": SECRET,
                                      "GEMINI_API_KEY": SECRET, "TAVILY_API_KEY": SECRET})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ALLOW_LIVE_TESTS", None)
        os.environ.pop("DAILY_BUDGET_INR", None)
        server = patch.object(paid, "_server", True)
        server.start()
        self.addCleanup(server.stop)

    def sarvam(self, answer):
        """The real Sarvam library and the real metering, over a fake network."""
        self.sent = []

        def network(request):
            self.sent.append(request)
            return answer(request)
        client = SarvamAI(api_subscription_key=SECRET,
                          httpx_client=sarvam.MeteredClient(transport=httpx.MockTransport(network)))
        return patch.object(sarvam, "client", lambda: client)

    def used(self, provider):
        return ledger.totals().get((provider, "server"), {})

    def chat(self, **options):
        return sarvam.client().chat.completions_v2(
            model="sarvam-105b-conversations", messages=[{"role": "user", "content": WORDS}],
            request_options={"max_retries": 0}, **options)


class CountingTests(LedgerCase):
    def test_speech_output_counts_characters(self):
        with self.sarvam(lambda _request: httpx.Response(200, json={"request_id": "1", "audios": [wav_b64()]})):
            tts.synthesize(WORDS, language_code="en-IN")
        self.assertEqual(self.used("sarvam"), {"tts_calls": 1, "tts_characters": len(WORDS)})

    def test_speech_input_counts_whole_seconds(self):
        with tempfile.TemporaryDirectory() as folder, self.sarvam(lambda _request: httpx.Response(
                200, json={"request_id": "1", "transcript": WORDS, "language_code": "en-IN"})), \
                patch.object(stt, "audio_duration_seconds", return_value=2.3):
            clip = Path(folder) / "clip.wav"
            clip.write_bytes(b"synthetic")
            self.assertEqual(stt.transcribe_file(clip, language_code="en-IN"), WORDS)
        self.assertEqual(self.used("sarvam"), {"stt_calls": 1, "stt_seconds": 3})

    def test_a_streamed_answer_counts_the_reported_tokens(self):
        def chunk(text, **more):
            return {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m", "choices": [
                {"index": 0, "delta": {"content": text}, "finish_reason": None}], **more}
        chunks = [chunk("one"), chunk("two", usage={"prompt_tokens": 900, "completion_tokens": 20, "total_tokens": 920,
                                                   "prompt_tokens_details": {"cached_tokens": 800}})]
        body = "".join(f"data: {json.dumps(row)}\n\n" for row in chunks) + "data: [DONE]\n\n"

        def answer(_request):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=iter([body.encode()]))
        with self.sarvam(answer):
            self.assertEqual(len(list(self.chat(stream=True))), 2)
            self.assertEqual(self.used("sarvam"), {
                "llm_calls": 1, "input_tokens": 900, "cached_input_tokens": 800, "output_tokens": 20})
            stream = self.chat(stream=True)  # The founder interrupts after the first words.
            next(stream)
            stream.close()
        self.assertEqual(self.used("sarvam")["llm_calls"], 2)

    def test_an_interrupted_answer_is_still_counted(self):
        pieces = [b'data: {"id":"1","object":"chat.completion.chunk","created":1,"model":"m","choices":[]}\n\n'] * 5
        with self.sarvam(lambda _request: httpx.Response(200, content=iter(pieces))):
            stream = self.chat(stream=True)
            next(stream)
            stream.close()
        used = self.used("sarvam")
        self.assertEqual(used["estimated_token_calls"], 1)
        self.assertGreater(used["input_tokens"], 0)

    def test_refused_and_lost_requests(self):
        with self.sarvam(lambda _request: httpx.Response(429, json={"error": {"code": "rate_limit"}})), \
                self.assertRaises(Exception):
            tts.synthesize(WORDS, language_code="en-IN")
        self.assertEqual(self.used("sarvam"), {"tts_calls": 1, "failed_calls": 1})

        def lost(_request):
            raise httpx.ReadTimeout("slow")
        with self.sarvam(lost), self.assertRaises(httpx.ReadTimeout):
            tts.synthesize(WORDS, language_code="en-IN")
        self.assertEqual(self.used("sarvam"), {"tts_calls": 2, "failed_calls": 2, "tts_characters": len(WORDS)})

    def test_gemini_and_search(self):
        reply = {"steps": [], "usage": {"total_input_tokens": 50, "total_output_tokens": 5, "total_thought_tokens": 2}}
        with patch.object(gemini, "_tracked_open", return_value=io.BytesIO(json.dumps(reply).encode())):
            gemini.request_interaction({"input": WORDS})
        self.assertEqual(self.used("gemini"), {"llm_calls": 1, "input_tokens": 50, "output_tokens": 7})
        page = httpx.Response(200, json={"results": []}, request=httpx.Request("POST", prices.TAVILY_URL))
        with patch.object(httpx, "post", return_value=page):
            prices.search_web(WORDS)
        self.assertEqual(self.used("tavily"), {"search_calls": 1})

    def test_no_secret_and_no_text_is_stored(self):
        self.test_speech_output_counts_characters()
        self.test_gemini_and_search()
        stored = self.file.read_bytes()
        for private in (SECRET, WORDS):
            self.assertNotIn(private.encode(), stored)
        with sqlite3.connect(self.file) as connection:
            self.assertEqual([row[1] for row in connection.execute("PRAGMA table_info(usage)")],
                             ["day", "provider", "source", "measure", "amount"])
        connection.close()
        with self.assertRaises(ValueError):
            ledger.add("sarvam", "server", reply=1)

    def test_a_call_that_cannot_be_counted_is_not_made(self):
        with patch.object(ledger, "_open", side_effect=sqlite3.OperationalError("locked")), \
                self.sarvam(lambda _request: self.fail("sent")), self.assertRaises(paid.PaidCallError):
            self.chat()


class ReportTests(LedgerCase):
    def test_report_shows_totals_cost_and_that_rates_are_unverified(self):
        ledger.add("sarvam", "server", stt_seconds=60, tts_characters=2000, llm_calls=3,
                   input_tokens=1_000_000, cached_input_tokens=400_000, output_tokens=100_000)
        ledger.add("tavily", "live_test", search_calls=2)
        text = usage_report.report(ledger.today())
        self.assertAlmostEqual(ledger.spent(), 0.49 + 6 + 6 + 0.1 + 2.5 + 1.6)
        for expected in ("the web server", "live tests and scripts", "Rs 16.69", "UNVERIFIED", "daily budget: Rs 100"):
            self.assertIn(expected, text)
        self.assertIn("Nothing was used", usage_report.report("2000-01-01"))

    def test_days_are_separate(self):
        with patch.object(ledger, "today", return_value="2027-01-01"):
            ledger.add("tavily", "server", search_calls=5)
        self.assertEqual(ledger.totals(), {})
        self.assertEqual(ledger.totals("2027-01-01")[("tavily", "server")]["search_calls"], 5)
