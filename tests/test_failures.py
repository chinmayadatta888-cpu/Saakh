"""Failure classes, the model chain and text-only replies. No live calls."""

import json
import logging
import socket
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import httpx
from sarvamai.core.api_error import ApiError

from app import agent, config, failures, gemini, providers, stt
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


CHAIN = ("gemini-one", "gemini-two", "sarvam-chat")
STALL = gemini.GeminiError(0, "x", category="timeout_response_headers")


class ChainTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.down = set()
        self.asked = []
        self.sarvam = Mock(return_value={"steps": ["sarvam"]})
        for patcher in (patch.object(config, "LLM_CHAIN", CHAIN),
                        patch.object(providers, "breaker", providers.Breaker()),
                        patch.object(providers.time, "monotonic", lambda: self.now),
                        patch.object(gemini, "request_interaction", self.gemini),
                        patch.object(providers, "_ask_sarvam", self.sarvam)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def gemini(self, payload, timeout):
        self.asked.append(payload["model"])
        if payload["model"] in self.down:
            raise STALL
        return {"steps": [payload["model"]]}

    def turn(self):
        """One fresh turn: the models asked, then the one that answered."""
        self.asked.clear()
        answered = providers.Chain().request(PAYLOAD)["model"]
        return list(self.asked), answered

    def test_models_are_tried_in_order(self):
        self.assertEqual(self.turn(), (["gemini-one"], "gemini-one"))
        self.down = {"gemini-one"}
        self.assertEqual(self.turn(), (["gemini-one", "gemini-two"], "gemini-two"))

    def test_two_failures_in_a_row_skip_gemini_for_a_minute_and_then_retry(self):
        self.down = {"gemini-one", "gemini-two"}
        self.assertEqual(self.turn(), (["gemini-one", "gemini-two"], "sarvam-chat"))
        self.now += 59
        self.assertEqual(self.turn(), ([], "sarvam-chat"))
        self.now += 2
        self.down.clear()
        self.assertEqual(self.turn(), (["gemini-one"], "gemini-one"))

    def test_a_failed_retry_skips_gemini_again_at_once(self):
        self.down = {"gemini-one", "gemini-two"}
        self.turn()
        self.now += 61
        self.assertEqual(self.turn(), (["gemini-one"], "sarvam-chat"))
        self.assertEqual(self.turn(), ([], "sarvam-chat"))

    def test_one_bad_model_is_skipped_while_the_other_keeps_working(self):
        self.down = {"gemini-one"}
        self.turn()
        self.turn()
        self.assertEqual(self.turn(), (["gemini-two"], "gemini-two"))

    def test_a_success_in_between_resets_the_count(self):
        for down in ({"gemini-one"}, set(), {"gemini-one"}):
            self.down = down
            self.turn()
        self.assertEqual(self.turn()[0], ["gemini-one", "gemini-two"])

    def test_the_model_that_answered_keeps_the_rest_of_the_turn(self):
        chain = providers.Chain()
        self.down = {"gemini-one"}
        self.assertEqual(chain.request(PAYLOAD)["model"], "gemini-two")
        self.down = set()
        self.assertEqual(chain.request(PAYLOAD)["model"], "gemini-two")

    def test_when_every_model_fails_the_class_survives(self):
        self.down = {"gemini-one", "gemini-two"}
        self.sarvam.side_effect = api_error(402, "insufficient_credits")
        with self.assertRaises(gemini.GeminiError) as caught:
            self.turn()
        self.assertEqual(caught.exception.status, 0)  # The agent must not retry the chain.
        self.assertEqual(failures.classify(caught.exception)[0], "credits")

    def test_chain_comes_from_the_environment(self):
        self.assertEqual(config.llm_chain({"LLM_CHAIN": " gemini-b, sarvam-x ,gemini-b"}), ("gemini-b", "sarvam-x"))
        self.assertEqual(config.llm_chain({}), config.DEFAULT_LLM_CHAIN)
        self.assertEqual(config.DEFAULT_LLM_CHAIN,
                         ("sarvam-105b-conversations", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"))
        self.assertEqual(config.llm_chain({"LLM_CHAIN": "typo"}), config.DEFAULT_LLM_CHAIN)

    def test_a_failing_first_model_is_skipped_too(self):
        self.sarvam.side_effect = api_error(503, "overloaded")
        with patch.object(config, "LLM_CHAIN", ("sarvam-chat", "gemini-one")):
            for _ in range(3):
                self.assertEqual(self.turn(), (["gemini-one"], "gemini-one"))
            self.assertEqual(self.sarvam.call_count, 2)
            self.now += 61
            self.sarvam.side_effect = None
            self.assertEqual(self.turn(), ([], "sarvam-chat"))

    def test_when_everything_is_paused_the_chain_still_tries(self):
        self.down = {"gemini-one", "gemini-two"}
        self.sarvam.side_effect = STALL
        for _ in range(2):
            with self.assertRaises(gemini.GeminiError):
                self.turn()
        self.sarvam.side_effect = None
        self.assertEqual(self.turn()[1], "sarvam-chat")

    def test_nobody_restarts_an_answer_that_was_partly_heard(self):
        def broken(_model, _payload, on_text=None):
            on_text("sarvam-chat", "Ask for an advance. ")
            raise STALL
        self.sarvam.side_effect = broken
        heard = []
        with patch.object(config, "LLM_CHAIN", ("sarvam-chat", "gemini-one")), \
                self.assertRaises(gemini.GeminiError):
            providers.Chain().request(PAYLOAD, lambda *piece: heard.append(piece))
        self.assertEqual((len(heard), self.asked), (1, []))

    def test_logs_tell_a_rate_limit_an_overload_and_a_timeout_apart(self):
        for failure, cause in ((api_error(429, "rate_limit_exceeded_error"), "rate_limited http=429"),
                               (api_error(503, "overloaded"), "overloaded http=503"),
                               (httpx.ReadTimeout("private detail"), "timeout http=None")):
            self.sarvam.side_effect = failure
            with self.subTest(cause=cause), patch.object(config, "LLM_CHAIN", ("sarvam-chat", "gemini-one")), \
                    patch.object(providers, "breaker", providers.Breaker()), \
                    self.assertLogs("app.providers", logging.WARNING) as logs:
                self.turn()
                self.assertIn(f"cause={cause}", logs.output[0])
                self.assertNotIn("private detail", logs.output[0])
                self.assertNotIn("secret", logs.output[0])


class TranslationTests(unittest.TestCase):
    @staticmethod
    def chunk(text=None, calls=None, finish=None):
        return NS(choices=[NS(delta=NS(content=text, tool_calls=calls), finish_reason=finish)], usage=None)

    @staticmethod
    def streaming(*chunks):
        client = Mock()
        client.chat.completions_v2.return_value = iter(chunks)
        return client

    def test_a_stream_that_stops_early_is_a_failure_and_a_cut_reply_is_incomplete(self):
        with self.assertRaises(gemini.GeminiError):
            providers._ask_sarvam("sarvam-chat", PAYLOAD, self.streaming(self.chunk("Do")))
        result = providers._ask_sarvam("sarvam-chat", PAYLOAD, self.streaming(self.chunk("Do", finish="length")))
        self.assertEqual(result["status"], "incomplete")

    def test_steps_and_tools_are_translated_both_ways(self):
        client = self.streaming(
            self.chunk("Do"), self.chunk("ne."),
            self.chunk(calls=[NS(index=0, id="c2", function=NS(name="undo_last", arguments=""))]),
            self.chunk(calls=[NS(index=1, id="c3", function=NS(name="get_overdue_dues", arguments="{}"))]),
            self.chunk(calls=[NS(index=0, id=None, function=NS(name=None, arguments='{"a": 1}'))], finish="tool_calls"),
            NS(choices=[], usage=NS(prompt_tokens=7, completion_tokens=3)))
        heard = []
        result = providers._ask_sarvam("sarvam-chat", PAYLOAD, client, lambda *piece: heard.append(piece))
        self.assertEqual(heard, [("sarvam-chat", "Do"), ("sarvam-chat", "ne.")])
        self.assertEqual([(s["id"], s["name"]) for s in result["steps"][1:]],
                         [("c2", "undo_last"), ("c3", "get_overdue_dues")])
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

    def test_each_turn_names_the_model_that_answered(self):
        self.agent.return_value = {**self.agent.return_value, "model": "sarvam-chat"}
        with self.assertLogs("app.agent", logging.INFO) as logs:
            events = self.stream(text="What should I do today?")
        self.assertEqual(events[1]["answered_by"], "sarvam-chat")
        self.assertIn("answered_by=sarvam-chat", "".join(logs.output))
        self.assertIsNone(self.stream(opening="silence")[1]["answered_by"])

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
