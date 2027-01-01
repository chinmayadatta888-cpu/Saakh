"""Streaming, cancellation and call openings, with fake services only."""

import base64
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import live, main, mentor, planner, store, stt
from app.i18n import LANGUAGES
from test_agent import answer
from test_api import ApiHarness
from test_support import fake_clients, wav_bytes


class LiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (patch.object(store, "DB_PATH", Path(temp.name) / "live.db"),
                        patch.dict(os.environ, {"PHONE_HASH_KEY": "live-tests-key-" * 4})):
            patcher.start()
            self.addCleanup(patcher.stop)
        store.init_db()
        self.agent = Mock(return_value=answer("That sounds good to me. What would you like to check next?"))
        self.clients = {**fake_clients(), "brain": "agent", "agent": self.agent}
        previous = main.app.state.mentor_clients
        main.app.state.mentor_clients = self.clients
        self.addCleanup(setattr, main.app.state, "mentor_clients", previous)
        self.http = ApiHarness(main.app)
        self.addCleanup(self.http.loop.close)
        self.token = self.http.post("/api/consent", json={
            "channel": "browser", "consent": True, "language": "en-IN"}).json()["browser_token"]
        self.founder = main._existing_founder("browser", browser_token=self.token)

    def stream(self, **payload):
        response = self.http.post("/api/converse/stream", json={
            "browser_token": self.token, "language": "en-IN", **payload})
        self.assertEqual(response.status_code, 200, response.text)
        return [json.loads(line) for line in response.text.splitlines()]

    def state(self, session_id):
        return store.get_conversation_session(session_id, self.founder["id"])["state"]

    def test_reply_is_streamed_one_sentence_at_a_time(self):
        events = self.stream(text="What should I do today?", opening="speech",
                             stt_ms=400, stt_audio_seconds=1.5)
        kinds = [event["type"] for event in events]
        self.assertEqual(kinds[:3], ["session", "reply", "audio"])
        self.assertEqual(kinds[-1], "done")
        self.assertGreaterEqual(kinds.count("audio"), 3)  # Disclosure plus two sentences.
        self.assertTrue(base64.b64decode(events[2]["audio_b64"]).startswith(b"RIFF"))
        done = events[-1]
        self.assertNotIn("audio_b64", done)
        self.assertEqual(done["cost_estimate"]["stt_audio_seconds"], 1.5)
        self.assertEqual(done["timings_ms"]["stt_ms"], 400)
        self.assertIn("first_audio", done["timings_ms"])
        spoken = [c.kwargs["text"] for c in self.clients["tts"].text_to_speech.convert.call_args_list]
        self.assertEqual(" ".join(spoken), events[1]["reply_text"])

    def test_silent_opening_greets_without_a_model_call(self):
        events = self.stream(opening="silence")
        self.assertIn("Saakh", events[1]["reply_text"])
        self.agent.assert_not_called()
        again = self.stream(opening="silence", session_id=events[0]["session_id"])
        self.assertEqual(again[1]["reply_text"], live.RETURNING_GREETING["en-IN"])

    def test_speaking_first_forgets_the_unheard_greeting(self):
        session_id = self.stream(opening="silence")[0]["session_id"]
        self.stream(text="What should I do today?", opening="speech", session_id=session_id)
        history = self.state(session_id)["conversation_history"]
        self.assertEqual([item["role"] for item in history], ["user", "assistant"])
        self.assertEqual(history[1]["content"].count("AI business partner"), 1)

    def test_a_heard_greeting_stays_in_history(self):
        session_id = self.stream(opening="silence")[0]["session_id"]
        self.stream(text="What should I do today?", session_id=session_id)
        history = self.state(session_id)["conversation_history"]
        self.assertEqual([item["role"] for item in history], ["assistant", "user", "assistant"])

    def test_plain_greeting_gets_the_one_line_introduction(self):
        for language, words in (("en-IN", "Hello Saakh!"), ("ta-IN", "வணக்கம்."), ("te-IN", "నమస్తే అండి")):
            with self.subTest(language=language):
                events = self.stream(text=words, opening="speech", language=language)
                self.assertEqual(events[1]["reply_text"], live.GREETING_REPLY[language])
        self.agent.assert_not_called()

    def test_greeting_detection_ignores_business_content(self):
        for text in ("hello", "Hi, hi", "Vanakkam", "good morning sir", "ஹலோ", "నమస్కారం"):
            self.assertTrue(live.is_plain_greeting(text), text)
        for text in ("", "sir", "hello I sold 10 plates", "ok", "வணக்கம் இன்று விற்பனை", "hi should I take it"):
            self.assertFalse(live.is_plain_greeting(text), text)

    def test_greeting_lines_carry_the_ai_disclosure(self):
        for language in LANGUAGES:
            self.assertTrue(planner._has_disclosure(live.GREETING_REPLY[language], language))

    def run_cancelled(self, session_id, text):
        """Start a turn, interrupt it while the fake agent is still working."""
        started, finish = threading.Event(), threading.Event()

        def slow(_payload):
            started.set()
            finish.wait(5)
            return answer("This must never be spoken to the caller.")

        events = []
        turn = live.Turn(events.append)
        outcome = {}

        def work():
            try:
                with live.finishing(turn):
                    mentor.converse(self.founder, session_id=session_id, language="en-IN", text=text,
                                    clients={**self.clients, "agent": slow, "turn": turn})
            except live.TurnCancelled:
                outcome["cancelled"] = True

        thread = threading.Thread(target=work)
        thread.start()
        self.assertTrue(started.wait(5))
        cancelled_at = time.perf_counter()
        turn.cancel.set()
        thread.join(5)
        outcome["seconds"] = time.perf_counter() - cancelled_at
        finish.set()
        return outcome, events

    def test_interrupting_the_agent_returns_quickly_and_keeps_what_was_said(self):
        session_id = self.stream(opening="silence")[0]["session_id"]
        outcome, events = self.run_cancelled(session_id, "My supplier wants payment today")
        self.assertTrue(outcome["cancelled"])
        self.assertLess(outcome["seconds"], 1)
        self.assertEqual([event["type"] for event in events], ["session"])
        self.assertEqual(live._locks, {})
        self.assertEqual(self.state(session_id)["conversation_history"][-1],
                         {"role": "user", "content": "My supplier wants payment today"})
        self.stream(text="Actually, what should I do?", session_id=session_id)
        sent = json.dumps(self.agent.call_args.args[0])
        self.assertIn("My supplier wants payment today", sent)

    def test_cancelling_during_speech_stops_further_sentences(self):
        events = []
        turn = live.Turn(events.append)
        turn.send = lambda event: (events.append(event),
                                   turn.cancel.set() if event["type"] == "audio" else None)
        with self.assertRaises(live.TurnCancelled), live.finishing(turn):
            mentor.converse(self.founder, language="en-IN", text="What should I do today?",
                            clients={**self.clients, "turn": turn})
        self.assertEqual([event["type"] for event in events].count("audio"), 1)
        self.assertEqual(live._locks, {})

    def test_stream_requires_consent_and_reports_failures_in_the_stream(self):
        missing = self.http.post("/api/converse/stream", json={"text": "", "language": "en-IN"})
        self.assertEqual(missing.status_code, 428)
        with patch.object(mentor, "converse", side_effect=RuntimeError("private detail")):
            events = self.stream(opening="silence")
        self.assertEqual((events[-1]["type"], events[-1]["kind"]), ("error", "internal"))
        self.assertNotIn("private detail", json.dumps(events))
        self.assertTrue(events[-1]["text"])

    def transcribe(self):
        return self.http.post("/api/transcribe", data={"browser_token": self.token, "language": "en-IN"},
                              files={"audio": ("a.wav", wav_bytes(), "audio/wav")})

    def test_transcribe_returns_text_without_touching_a_session(self):
        body = self.transcribe().json()
        self.assertEqual(body["transcript"], "Synthetic shop note")
        self.assertEqual(body["audio_seconds"], 1)
        self.agent.assert_not_called()

    def test_transcribe_treats_silence_as_empty_but_reports_service_errors(self):
        self.clients["stt"].speech_to_text.transcribe.return_value = SimpleNamespace(transcript=" ")
        self.assertEqual(self.transcribe().json()["transcript"], "")
        with patch.object(stt, "transcribe_file", side_effect=stt.TranscriptionError("x", status_code=402)):
            self.assertEqual(self.transcribe().status_code, 402)

    def test_sentence_splitting(self):
        self.assertEqual(live.split_sentences("Do not accept it. The gap is ₹6,800.50 today. Ask for an advance?"),
                         ["Do not accept it.", "The gap is ₹6,800.50 today.", "Ask for an advance?"])
        self.assertEqual(live.split_sentences("You need Rs. 500 before Monday. Ok?"),
                         ["You need Rs. 500 before Monday. Ok?"])


if __name__ == "__main__":
    unittest.main()
