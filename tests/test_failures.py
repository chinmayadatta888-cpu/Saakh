"""Failure classes, the model chain and text-only replies. No live calls."""

import json
import logging
import socket
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import httpx
from sarvamai.core.api_error import ApiError

from app import agent, failures, gemini, providers, stt
from test_live import LiveTests as _LiveTests


def api_error(status, code):
    return ApiError(status_code=status, headers={"api-key": "secret"},
                    body={"error": {"code": code, "message": "private detail"}})


class ClassifyTests(unittest.TestCase):
    def test_each_failure_has_a_class_and_a_safe_reason(self):
        for exc, kind in (
            (api_error(402, "insufficient_credits"), "credits"),
            (api_error(429, "insufficient_quota_error"), "credits"),
            (api_error(429, "rate_limit_exceeded_error"), "busy"),
            (api_error(403, "invalid_api_key_error"), "key"),
            (api_error(500, "internal_server_error"), "service"),
            (httpx.ReadTimeout("private detail"), "timeout"),
            (httpx.ConnectError("private detail"), "unreachable"),
            (socket.gaierror("private detail"), "unreachable"),
            (gemini.GeminiError(0, "x", category="timeout_response_headers"), "timeout"),
            (gemini.GeminiError(503, '{"error": {"status": "UNAVAILABLE"}}', category="http_error"), "busy"),
            (gemini.GeminiError(400, '{"error": {"details": [{"reason": "API_KEY_INVALID"}]}}'), "key"),
            (gemini.GeminiError(0, "x", category="missing_key"), "key"),
            (KeyError("SARVAM_API_KEY"), "key"),
            (OSError(28, "No space left on device"), "internal"),
            (KeyError("some_field"), "internal"),
            (ValueError("private detail"), "internal"),
        ):
            with self.subTest(exc=type(exc).__name__, kind=kind):
                found, _status, reason = failures.classify(exc)
                self.assertEqual(found, kind)
                self.assertNotIn("private detail", reason)
                self.assertNotIn("secret", reason)


PAYLOAD = {
    "model": "gemini-test", "system_instruction": "rules",
    "input": [gemini.text_step("user_input", "ledger"), gemini.text_step("user_input", "hello"),
              {"type": "thought", "signature": "private"},
              {"type": "function_call", "id": "c1", "name": "undo_last", "arguments": {}},
              {"type": "function_result", "call_id": "c1", "name": "undo_last",
               "result": [{"type": "text", "text": "{}"}]}],
    "tools": [{"type": "function", "name": "undo_last", "description": "d", "parameters": {"type": "object"}}],
    "generation_config": {"max_output_tokens": 100},
}


class ChainTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(providers, "_gemini_resumes_at", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_gemini_answer_is_used_directly(self):
        with patch.object(gemini, "request_interaction", return_value={"steps": []}), \
                patch.object(providers, "_ask_sarvam") as sarvam:
            self.assertEqual(providers.request(PAYLOAD), {"steps": []})
        sarvam.assert_not_called()

    def test_stalled_gemini_falls_over_and_is_then_skipped(self):
        stalled = gemini.GeminiError(0, "x", category="timeout_response_headers")
        with patch.object(gemini, "request_interaction", side_effect=stalled) as first, \
                patch.object(providers, "_ask_sarvam", return_value={"steps": ["ok"]}):
            for _ in range(2):
                self.assertEqual(providers.request(PAYLOAD), {"steps": ["ok"]})
        self.assertEqual(first.call_count, 1)

    def test_when_every_model_fails_the_class_survives(self):
        with patch.object(gemini, "request_interaction", side_effect=gemini.GeminiError(503, "")), \
                patch.object(providers, "_ask_sarvam", side_effect=api_error(402, "insufficient_credits")), \
                self.assertRaises(gemini.GeminiError) as caught:
            providers.request(PAYLOAD)
        self.assertEqual(caught.exception.status, 0)  # The agent must not retry the chain.
        self.assertEqual(failures.classify(caught.exception)[0], "credits")

    def test_steps_and_tools_are_translated_both_ways(self):
        call = NS(id="c2", function=NS(name="undo_last", arguments='{"a": 1}'))
        reply = NS(choices=[NS(message=NS(content="Done.", tool_calls=[call]))],
                   usage=NS(prompt_tokens=7, completion_tokens=3))
        client = Mock()
        client.chat.completions_v2.return_value = reply
        result = providers._ask_sarvam(PAYLOAD, client)
        sent = client.chat.completions_v2.call_args.kwargs
        self.assertEqual([m["role"] for m in sent["messages"]], ["system", "user", "assistant", "tool"])
        self.assertEqual(sent["tools"][0]["function"]["name"], "undo_last")
        self.assertNotIn("private", json.dumps(sent["messages"]))
        self.assertEqual(gemini.output_text(result["steps"]), "Done.")
        self.assertEqual(result["steps"][1]["arguments"], {"a": 1})
        self.assertEqual(result["usage"]["total_input_tokens"], 7)


class TimingTests(unittest.TestCase):
    """Whatever the model claims, later money and a repeated cost never change the cash gap."""

    def gap(self, text, inflows, outflows=()):
        args = {"cash_on_hand": 500, "order_upfront_cost": 3000, "committed_outflows": list(outflows),
                "expected_inflows": [{"amount": amount, "within_window": True} for amount in inflows]}
        return agent.dispatch("calculate_cash_gap", args, founder_id=1, state={}, user_text=text,
                              basis=agent._values(args), extras={})["cash_gap"]

    def test_delayed_money_is_not_cash_today(self):
        for text in ("They pay 10000 after 30 days, materials cost 3000 now, I have 500",
                     "An order for 10,000 needs 3,000 of materials today. They pay in two weeks. I have 500",
                     "They pay 10000 next month. Materials are 3000, I have 500",
                     "కస్టమర్ 30 రోజుల తర్వాత 10000 ఇస్తారు, సామాను ఖర్చు ఇప్పుడు 3000, నా దగ్గర 500",
                     "வாடிக்கையாளர் 30 நாட்களுக்குப் பிறகு 10000 தருவார், பொருள் செலவு இப்போது 3000, என்னிடம் 500",
                     "வாடிக்கையாளர் 30 நாள் கழித்து 10000 தருவார், செலவு 3000, என்னிடம் 500"):
            with self.subTest(text=text):
                self.assertEqual(self.gap(text, [10000]), 2500)

    def test_money_paid_at_once_still_counts(self):
        for text in ("They pay 2000 today and 8000 after 30 days. Cost 3000, I have 500",
                     "2000 ఇప్పుడు ఇస్తారు, 8000 నెల తర్వాత. ఖర్చు 3000, నా దగ్గర 500",
                     "2000 இப்போது தருவார், 8000 அடுத்த மாதம். செலவு 3000, என்னிடம் 500"):
            with self.subTest(text=text):
                self.assertEqual(self.gap(text, [2000, 8000]), 500)
        self.assertEqual(self.gap("They pay 3000 today. Cost 3000, I have 500", [3000]), 0)

    def test_the_order_cost_is_counted_once(self):
        text = "They pay 10000 after 30 days, materials cost 3000 now, I have 500"
        self.assertEqual(self.gap(text, [10000], [3000]), 2500)
        self.assertEqual(self.gap(text + " and I owe another 3000 in rent", [10000], [3000]), 5500)


class CallFailureTests(_LiveTests):
    def test_failed_voice_still_delivers_the_text_and_says_why(self):
        self.clients["tts"].text_to_speech.convert.side_effect = api_error(402, "insufficient_credits")
        with self.assertLogs("app.mentor", logging.ERROR) as logs:
            events = self.stream(opening="silence")
        self.assertEqual([e["type"] for e in events], ["session", "reply", "speech_error", "done"])
        self.assertEqual(events[2]["kind"], "credits")
        self.assertIn("http=402 reason=insufficient_credits", logs.output[0])
        self.assertNotIn("private detail", str(logs.output))

    def test_unreachable_speech_recognition_is_not_mistaken_for_silence(self):
        self.clients["stt"].speech_to_text.transcribe.side_effect = httpx.ConnectError("private detail")
        response = self.http.post("/api/transcribe", data={"browser_token": self.token, "language": "en-IN"},
                                  files={"audio": ("a.wav", b"RIFF", "audio/wav")})
        self.assertEqual((response.status_code, response.json()["kind"]), (502, "unreachable"))

    def test_scripts_are_revalidated_after_an_update(self):
        self.assertEqual(self.http.get("/web/app.js").headers["cache-control"], "no-cache")


for _name in [name for name in dir(_LiveTests) if name.startswith("test_")]:
    setattr(CallFailureTests, _name, None)  # Only the harness is reused.
del _LiveTests

if __name__ == "__main__":
    unittest.main()
