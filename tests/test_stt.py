import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from sarvamai.core.api_error import ApiError

from app.stt import TranscriptionError, transcribe_file


class TranscriptionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.audio = Path(temp.name) / "sample.wav"
        self.audio.write_bytes(b"synthetic audio bytes")
        self.transcribe = Mock()
        self.client = SimpleNamespace(speech_to_text=SimpleNamespace(transcribe=self.transcribe))

    def test_default_mode_and_latency_logging(self):
        def transcribe(**kwargs):
            self.assertEqual(kwargs["file"].read(), b"synthetic audio bytes")
            self.assertEqual(kwargs["mode"], "codemix")
            self.assertEqual(kwargs["model"], "saaras:v4")
            self.assertEqual(kwargs["language_code"], "ta-IN")
            self.assertEqual(kwargs["request_options"]["max_retries"], 0)
            return SimpleNamespace(transcript="வணக்கம்")

        self.transcribe.side_effect = transcribe
        with self.assertLogs("app.stt", level="INFO") as logs:
            self.assertEqual(transcribe_file(self.audio, client=self.client), "வணக்கம்")
        self.assertIn("ms", logs.output[0])

    def test_service_errors_are_clear(self):
        for status, expected in ((402, "credits"), (403, "access"), (400, "format"), (500, "try again")):
            with self.subTest(status=status):
                self.transcribe.side_effect = ApiError(status_code=status)
                with self.assertRaisesRegex(TranscriptionError, expected):
                    transcribe_file(self.audio, client=self.client)

    def test_empty_transcript_and_bad_mode(self):
        self.transcribe.return_value = SimpleNamespace(transcript=" ")
        with self.assertRaisesRegex(TranscriptionError, "empty transcript"):
            transcribe_file(self.audio, client=self.client)
        with self.assertRaisesRegex(ValueError, "mode"):
            transcribe_file(self.audio, mode="invalid", client=self.client)

    def test_selected_language_hint_and_detected_language_metadata(self):
        self.transcribe.return_value = SimpleNamespace(transcript="Hello", language_code="en-IN")
        result = transcribe_file(
            self.audio, mode="transcribe", language_code="en-IN", client=self.client,
            return_metadata=True,
        )
        self.assertEqual(result, {"transcript": "Hello", "language_code": "en-IN"})
        self.assertEqual(self.transcribe.call_args.kwargs["language_code"], "en-IN")
        with self.assertRaisesRegex(ValueError, "ta-IN"):
            transcribe_file(self.audio, language_code="fr-FR", client=self.client)


if __name__ == "__main__":
    unittest.main()
