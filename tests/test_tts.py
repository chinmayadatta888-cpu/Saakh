import base64
import contextlib
import io
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from app import insight, store, tts
from data.seed_demo import seed_demo
from scripts import tts_voice_test


def wav_b64(frames=b"\x01\x00" * 12, rate=22050):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def fake_client(*audios):
    convert = Mock(side_effect=[SimpleNamespace(audios=[audio]) for audio in audios])
    return SimpleNamespace(text_to_speech=SimpleNamespace(convert=convert))


class TamilSpeechTests(unittest.TestCase):
    def test_indian_number_formatting(self):
        self.assertEqual(tts.format_numbers("₹12345.67 மற்றும் ₹1234567."),
                         "₹12,345.67 மற்றும் ₹12,34,567.")
        self.assertEqual(tts.format_numbers("₹1,23,456, 1234, 00012345"),
                         "₹1,23,456, 1234, 00012345")

    def test_chunks_preserve_words_and_limit(self):
        text = "விற்பனை உயர்ந்தது. செலவையும் பார்க்கலாம். " * 130
        chunks = tts.chunk_text(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(0 < len(c) <= tts.MAX_CHARACTERS for c in chunks))
        self.assertEqual(" ".join(chunks), text.strip())
        self.assertEqual(tts.chunk_text("abc", limit=3), ["abc"])
        with self.assertRaises(ValueError):
            tts.chunk_text("abc", limit=0)

    def test_long_unbroken_text_is_bounded(self):
        chunks = tts.chunk_text("அ" * 5001)
        self.assertEqual("".join(chunks), "அ" * 5001)
        self.assertTrue(all(len(c) <= 2500 for c in chunks))

    def test_speak_sends_explicit_tamil_voice_and_settings(self):
        client = fake_client(wav_b64())
        audio = tts.speak("நிலுவை ₹12345.", speaker="ratan", client=client)
        self.assertTrue(base64.b64decode(audio).startswith(b"RIFF"))
        opts = client.text_to_speech.convert.call_args.kwargs
        self.assertEqual(opts["text"], "நிலுவை ₹12,345.")
        self.assertEqual(opts["language_code"], "ta-IN")
        self.assertEqual(opts["model"], "bulbul:v3")
        self.assertEqual(opts["speaker"], "ratan")
        self.assertEqual(opts["request_options"]["max_retries"], 0)

    def test_each_language_uses_its_configured_v3_speaker_and_language_code(self):
        settings = (("ta-IN", "TTS_SPEAKER_TA"), ("te-IN", "TTS_SPEAKER_TE"),
                    ("en-IN", "TTS_SPEAKER_EN"))
        for code, setting in settings:
            with self.subTest(language=code):
                client = fake_client(wav_b64())
                result = tts.synthesize("A short test.", language_code=code, client=client)
                options = client.text_to_speech.convert.call_args.kwargs
                self.assertEqual(options["language_code"], code)
                self.assertEqual(options["model"], "bulbul:v3")
                self.assertEqual(options["speaker"], getattr(tts.config, setting))
                self.assertEqual(result["language_code"], code)
                self.assertAlmostEqual(
                    result["estimated_cost_inr"], len("A short test.") * 3.0 / 1000, places=6
                )

    def test_configured_speaker_and_pace_reach_mock_client_per_language(self):
        settings = (
            ("ta-IN", "TTS_SPEAKER_TA", "TTS_PACE_TA", "ritu", 1.1),
            ("te-IN", "TTS_SPEAKER_TE", "TTS_PACE_TE", "priya", 0.8),
            ("en-IN", "TTS_SPEAKER_EN", "TTS_PACE_EN", "shubh", 1.2),
        )
        for language, speaker_setting, pace_setting, speaker, pace in settings:
            with self.subTest(language=language), \
                    patch.object(tts.config, speaker_setting, speaker), \
                    patch.object(tts.config, pace_setting, pace):
                client = fake_client(wav_b64())
                tts.synthesize("Short voice check.", language_code=language, client=client)
                options = client.text_to_speech.convert.call_args.kwargs
                self.assertEqual(options["speaker"], speaker)
                self.assertEqual(options["pace"], pace)

    def test_optional_voice_comparison_script_is_six_mocked_samples_only(self):
        with tempfile.TemporaryDirectory() as temp:
            output_dir = Path(temp) / "voice_samples"
            with patch.object(tts_voice_test.tts, "synthesize", return_value={
                "audio_b64": wav_b64(), "estimated_cost_inr": 1.0, "latency_ms": 1,
            }) as synthesize, patch.object(tts_voice_test.paid, "require_live_tests"), contextlib.redirect_stdout(io.StringIO()):
                tts_voice_test.main(["--output-dir", str(output_dir)])
            self.assertEqual(synthesize.call_count, 6)
            self.assertEqual(len(list(output_dir.glob("*.wav"))), 6)

    def test_chunk_audio_is_joined_as_one_wav(self):
        first, second = b"\x01\x00" * 10, b"\x02\x00" * 15
        client = fake_client(wav_b64(first), wav_b64(second))
        result = tts.synthesize("அ" * 2501, client=client)
        with wave.open(io.BytesIO(base64.b64decode(result["audio_b64"])), "rb") as wav:
            self.assertEqual(wav.readframes(wav.getnframes()), first + second)
        self.assertEqual(result["chunks"], 2)
        self.assertEqual(result["characters"], 2501)
        self.assertGreaterEqual(result["latency_ms"], 0)
        self.assertEqual(client.text_to_speech.convert.call_count, 2)

    def test_multi_sentence_audio_chunks_keep_every_sentence_in_order(self):
        sentences = [
            f"Sentence {number}: " + ("clear spoken words " * 28) + "."
            for number in range(1, 7)
        ]
        text = " ".join(sentences)
        expected_chunks = tts.chunk_text(text)
        frame_parts = [bytes((number, 0)) * (number + 3)
                       for number in range(1, len(expected_chunks) + 1)]
        convert = Mock(side_effect=[
            SimpleNamespace(audios=[wav_b64(frames)]) for frames in frame_parts
        ])
        client = SimpleNamespace(text_to_speech=SimpleNamespace(convert=convert))

        result = tts.synthesize(text, client=client)
        sent_chunks = [call.kwargs["text"] for call in convert.call_args_list]
        self.assertEqual(sent_chunks, expected_chunks)
        self.assertEqual(" ".join(sent_chunks), text)
        self.assertEqual(result["audio_chunks_returned"], len(frame_parts))
        self.assertEqual(len(result["audio_chunks_b64"]), len(frame_parts))
        for encoded, frames in zip(result["audio_chunks_b64"], frame_parts):
            with wave.open(io.BytesIO(base64.b64decode(encoded)), "rb") as audio:
                self.assertEqual(audio.readframes(audio.getnframes()), frames)
        positions = [" ".join(sent_chunks).index(sentence) for sentence in sentences]
        self.assertEqual(positions, sorted(positions))
        with wave.open(io.BytesIO(base64.b64decode(result["audio_b64"])), "rb") as audio:
            self.assertEqual(audio.readframes(audio.getnframes()), b"".join(frame_parts))

    def test_sentence_boundaries_include_indic_danda_and_final_sentence(self):
        text = "முதல் வாக்கியம்। இரண்டாம் வாக்கியம்! கடைசி வாக்கியம்?"
        chunks = tts.chunk_text(text, limit=22)
        self.assertEqual(" ".join(chunks), text)
        self.assertTrue(chunks[0].endswith("।"))
        self.assertTrue(chunks[-1].endswith("?"))

    def test_invalid_audio_is_reported(self):
        for audio in ("not base64", base64.b64encode(b"not wav").decode("ascii")):
            with self.subTest(audio=audio), self.assertRaises(ValueError):
                tts.speak("வணக்கம்", client=fake_client(audio))
        with self.assertRaises(ValueError):
            tts._join_wavs([wav_b64(rate=16000), wav_b64(rate=22050)])
        client = SimpleNamespace(text_to_speech=SimpleNamespace(
            convert=Mock(return_value=SimpleNamespace(audios=[]))))
        with self.assertRaises(ValueError):
            tts.speak("வணக்கம்", client=client)

    def test_invalid_inputs_do_not_call_service(self):
        client = fake_client()
        for text, voice, pace in (("", "ishita", 0.9), ("   ", "ishita", 0.9),
                                  ("வணக்கம்", "unknown", 0.9), ("வணக்கம்", "ishita", 3)):
            with self.subTest(text=text, voice=voice, pace=pace), self.assertRaises(ValueError):
                tts.speak(text, speaker=voice, pace=pace, client=client)
        client.text_to_speech.convert.assert_not_called()

    def test_provider_error_propagates_without_retry(self):
        convert = Mock(side_effect=RuntimeError("service unavailable"))
        client = SimpleNamespace(text_to_speech=SimpleNamespace(convert=convert))
        with self.assertRaises(RuntimeError):
            tts.speak("வணக்கம்", client=client)
        self.assertEqual(convert.call_count, 1)

    def test_saved_insight_can_be_spoken_offline(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, "DB_PATH", Path(temp) / "demo.db"):
            store.init_db()
            founder = seed_demo("2026-12-18")["founder_id"]
            result = insight.make_insight(founder, as_of="2026-12-18")
            client = fake_client(wav_b64())
            audio = tts.speak(result["text"], client=client)
            self.assertTrue(base64.b64decode(audio).startswith(b"RIFF"))
            self.assertEqual(client.text_to_speech.convert.call_args.kwargs["text"], result["text"])


if __name__ == "__main__":
    unittest.main()
