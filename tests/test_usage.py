import unittest
from types import SimpleNamespace

from app import usage


class UsageTests(unittest.TestCase):
    def test_exact_billable_units_and_published_rate_math(self):
        total, breakdown = usage.estimate_turn_cost(
            stt_audio_seconds=1.1,
            tts_characters=500,
            input_tokens=1000,
            cached_input_tokens=200,
            output_tokens=400,
        )
        self.assertEqual(breakdown["stt_billable_seconds"], 2)
        self.assertEqual(breakdown["stt_inr"], 0.016333)
        self.assertEqual(breakdown["tts_inr"], 1.5)
        self.assertEqual(breakdown["llm_inr"], 0.01805)
        self.assertEqual(total, 1.534383)

    def test_provider_token_counts_are_used_and_cached_tokens_are_separate(self):
        response = SimpleNamespace(usage=SimpleNamespace(
            prompt_tokens=150, completion_tokens=20,
            prompt_tokens_details=SimpleNamespace(cached_tokens=50),
        ))
        counts = usage.response_token_usage(response, [{"role": "user", "content": "hi"}], "ok")
        self.assertEqual(counts, {
            "input_tokens": 150, "cached_input_tokens": 50, "output_tokens": 20,
            "calls": 1, "estimated": False,
        })

    def test_missing_provider_usage_is_marked_estimated(self):
        response = SimpleNamespace(choices=[])
        counts = usage.response_token_usage(response, [{"role": "user", "content": "hello"}], "yes")
        self.assertTrue(counts["estimated"])
        self.assertGreater(counts["input_tokens"], 0)
        self.assertGreater(counts["output_tokens"], 0)

    def test_rolling_rate_is_weighted_by_recorded_call_duration(self):
        rate = usage.rolling_rate_per_minute([
            {"cost_inr": 0.10, "duration_seconds": 30},
            {"cost_inr": 0.20, "duration_seconds": 30},
        ])
        self.assertEqual(rate, 0.3)


if __name__ == "__main__":
    unittest.main()
