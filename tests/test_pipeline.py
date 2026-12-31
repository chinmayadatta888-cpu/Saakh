import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import chain, pipeline, store, stt, tts
from app.extract import ExtractionError
from data.seed_demo import seed_demo
from test_support import FACTS, fake_clients, wav_bytes


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp_path = Path(temp.name)
        db_patch = patch.object(store, "DB_PATH", self.temp_path / "pipeline.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        lan_patch = patch.dict("os.environ", {"PUBLIC_BASE_URL": "http://192.168.1.42:8000"})
        lan_patch.start()
        self.addCleanup(lan_patch.stop)
        store.init_db()
        self.audio_path = self.temp_path / "sample.wav"
        self.audio_path.write_bytes(wav_bytes(1))

    def test_audio_happy_path_saves_chained_grade_c_entries_and_returns_costs(self):
        # The pipeline uses today's India date for the new entry and insight
        # window, so seed the synthetic history relative to the same day.
        founder_id = seed_demo()["founder_id"]
        clients = fake_clients()
        founder = store.get_founder(founder_id)
        result = pipeline.process_audio(self.audio_path, founder, clients=clients)
        self.assertEqual(result["saved_entry_count"], 3)
        self.assertEqual(result["insight"]["rule"], "input_cost_rise")
        self.assertEqual(result["transcript"], "Synthetic shop note")
        self.assertTrue(result["audio_b64"])
        self.assertEqual(result["card_url"], f"http://192.168.1.42:8000/card/{founder['slug']}")
        self.assertIn("stt", result["timings_ms"])
        self.assertIn("extract", result["timings_ms"])
        self.assertIn("save", result["timings_ms"])
        self.assertIn("insight", result["timings_ms"])
        self.assertIn("tts", result["timings_ms"])
        for key in ("stt_ms", "extract_ms", "plan_ms", "rewrite_ms", "tts_ms", "total_ms"):
            self.assertIn(key, result["timings_ms"])
        self.assertEqual(result["estimated_cost_breakdown"]["stt_inr"], 0.008167)
        self.assertIn("cost_estimate", result)
        self.assertGreater(result["cost_estimate"]["breakdown_inr"]["tts_characters"], 0)
        self.assertLess(result["estimated_cost_inr"], 5)
        self.assertEqual(result["incomplete_count"], 0)
        rows = store.list_entries(founder_id)
        self.assertTrue(chain.verify_chain(rows))
        self.assertTrue(all(row["grade"] == "C" for row in rows))

    def test_empty_transcript_fails_before_extraction_or_saving(self):
        founder_id = store.get_or_create_founder("empty-transcript", "Synthetic", is_demo=True)
        clients = fake_clients(transcript=" ")
        with self.assertRaises(stt.TranscriptionError):
            pipeline.process_audio(self.audio_path, store.get_founder(founder_id), clients=clients)
        self.assertEqual(clients["extract"].chat.completions.call_count, 0)
        self.assertEqual(store.list_entries(founder_id), [])

    def test_extraction_failure_is_retried_once_and_writes_no_turn(self):
        founder_id = store.get_or_create_founder("bad-extract", "Synthetic", is_demo=True)
        clients = fake_clients(completions=["invalid", "still invalid"])
        with self.assertRaises(ExtractionError):
            pipeline.process_audio(self.audio_path, store.get_founder(founder_id), clients=clients)
        self.assertEqual(clients["extract"].chat.completions.call_count, 2)
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM turns WHERE founder_id = ?",
                                        (founder_id,)).fetchone()[0], 0)

    def test_text_path_returns_insufficient_data_in_the_selected_language(self):
        founder_id = store.get_or_create_founder("new-founder", "Synthetic", is_demo=True)
        result = pipeline.process_text(
            "సింథటిక్ తెలుగు వ్యాపార గమనిక", store.get_founder(founder_id),
            language="en-IN", clients=fake_clients(),
        )
        self.assertEqual(result["insight"]["rule"], "insufficient_data")
        self.assertIn("not enough recorded business days", result["insight"]["text"].lower())
        self.assertEqual(result["insight"]["language"], "en-IN")
        self.assertNotRegex(result["insight"]["text"], r"[\u0B80-\u0BFF\u0C00-\u0C7F]")
        self.assertEqual(result["saved_entry_count"], len(FACTS["sold"] + FACTS["spent"] + FACTS["owed_to_me"]))
        self.assertIsNotNone(store.list_entries(founder_id)[0]["hash"])

    def test_audio_path_uses_selected_language_for_stt_insight_and_tts(self):
        founder_id = seed_demo("2026-12-19")["founder_id"]
        clients = fake_clients(transcript="తెలుగు మాట, English mix")
        result = pipeline.process_audio(
            self.audio_path, store.get_founder(founder_id), language="te-IN", clients=clients
        )
        stt_options = clients["stt"].speech_to_text.transcribe.call_args.kwargs
        tts_options = clients["tts"].text_to_speech.convert.call_args.kwargs
        self.assertEqual(stt_options["language_code"], "te-IN")
        self.assertEqual(stt_options["mode"], "codemix")
        self.assertEqual(result["insight"]["language"], "te-IN")
        self.assertRegex(result["insight"]["text"], r"[\u0C00-\u0C7F]")
        self.assertEqual(tts_options["language_code"], "te-IN")
        self.assertEqual(tts_options["speaker"], tts.config.TTS_SPEAKER_TE)


if __name__ == "__main__":
    unittest.main()
