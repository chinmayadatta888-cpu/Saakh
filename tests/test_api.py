import asyncio
import logging
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from app import config, identity, main, store, stt
from test_support import fake_clients, wav_bytes


class ApiHarness:
    def __init__(self, app):
        self.loop = asyncio.new_event_loop()
        self.transport = httpx.ASGITransport(app=app)

    async def _request(self, method, path, **kwargs):
        async with httpx.AsyncClient(transport=self.transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    def request(self, method, path, **kwargs):
        return self.loop.run_until_complete(self._request(method, path, **kwargs))

    def get(self, path, **kwargs):
        return self.request("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self.request("POST", path, **kwargs)


class ApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_patch = patch.object(store, "DB_PATH", Path(temp.name) / "api.db")
        db_patch.start()
        self.addCleanup(db_patch.stop)
        key_patch = patch.dict(os.environ, {"PHONE_HASH_KEY": "api-tests-key-" * 4})
        key_patch.start()
        self.addCleanup(key_patch.stop)
        login = patch.object(config, "PHONE_PIN_LOGIN", True)  # These tests keep the later login working.
        login.start()
        self.addCleanup(login.stop)
        self.client = ApiHarness(main.app)
        self.lifespan = main.app.router.lifespan_context(main.app)
        self.client.loop.run_until_complete(self.lifespan.__aenter__())
        self.logger_levels = {
            name: logging.getLogger(name).level
            for name in ("httpx", "app.main", "app.pipeline", "app.stt", "app.tts")
        }
        for name in self.logger_levels:
            logging.getLogger(name).setLevel(logging.WARNING)

    def tearDown(self):
        for name, level in self.logger_levels.items():
            logging.getLogger(name).setLevel(level)
        self.client.loop.run_until_complete(self.lifespan.__aexit__(None, None, None))
        self.client.loop.close()

    def create_browser_profile(self, language=None):
        payload = {"channel": "browser", "consent": True}
        if language:
            payload["language"] = language
        response = self.client.post("/api/consent", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_health_and_consent_required_flow(self):
        self.assertEqual(self.client.get("/health").json(), {"ok": True})
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)
        denied = self.client.post("/api/consent", json={"channel": "browser", "consent": False})
        self.assertFalse(denied.json()["accepted"])
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)
        response = self.client.post(
            "/api/turn_text", json={"transcript": "synthetic", "caller_number": "9876543210"}
        )
        self.assertEqual(response.status_code, 428)
        created = self.client.post("/api/consent", json={
            "channel": "caller", "caller_number": "9876543210", "consent": True,
        })
        self.assertEqual(created.status_code, 200)
        self.assertTrue(created.json()["accepted"])

    def test_converse_requires_consent_and_does_not_save_before_confirmation(self):
        missing = self.client.post("/api/converse", json={"text": ""},
                                   headers={"X-Saakh-Language": "en-IN"})
        self.assertEqual(missing.status_code, 428)
        self.assertIn("agree", missing.json()["text"].lower())
        profile = self.create_browser_profile("en-IN")
        clients = fake_clients()
        previous = main.app.state.mentor_clients
        main.app.state.mentor_clients = clients
        try:
            opening = self.client.post("/api/converse", json={
                "browser_token": profile["browser_token"], "language": "en-IN", "text": "",
            })
            self.assertEqual(opening.status_code, 200, opening.text)
            session_id = opening.json()["session_id"]
            pending = self.client.post("/api/converse", json={
                "browser_token": profile["browser_token"], "language": "en-IN",
                "session_id": session_id, "text": "Synthetic shop note",
            })
            self.assertEqual(pending.json()["stage"], "CONFIRM")
            self.assertTrue(pending.json()["facts_pending"])
            founder = identity.identify_or_create("browser", browser_token=profile["browser_token"])
            self.assertEqual(store.list_entries(founder["id"]), [])
            saved = self.client.post("/api/converse", json={
                "browser_token": profile["browser_token"], "language": "en-IN",
                "session_id": session_id, "text": "Yes",
            })
            self.assertEqual(saved.json()["stage"], "INSIGHT")
            self.assertEqual(saved.json()["saved_entry_count"], 3)
            self.assertEqual(saved.json()["verifier_status"], "verified")
            self.assertEqual(saved.json()["rewrite_status"], "skipped_en")
            self.assertEqual(len(store.list_entries(founder["id"])), 3)
        finally:
            main.app.state.mentor_clients = previous

    def test_converse_accepts_fake_transcription_from_multipart_audio(self):
        profile = self.create_browser_profile("en-IN")
        clients = fake_clients(transcript="Synthetic voice note")
        previous = main.app.state.mentor_clients
        main.app.state.mentor_clients = clients
        try:
            response = self.client.post("/api/converse", data={
                "browser_token": profile["browser_token"], "language": "en-IN", "mode": "transcribe",
            }, files={"audio": ("note.wav", wav_bytes(), "audio/wav")})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["transcript"], "Synthetic voice note")
            self.assertEqual(response.json()["stage"], "CONFIRM")
            self.assertIn("stt", response.json()["timings_ms"])
        finally:
            main.app.state.mentor_clients = previous

    def test_missing_phone_hash_key_has_clear_setup_message_and_creates_no_profile(self):
        with patch.dict(os.environ, {"PHONE_HASH_KEY": "too-short"}):
            response = self.client.post("/api/consent", json={
                "channel": "browser", "browser_token": identity.new_browser_token(), "consent": True,
            })
        self.assertEqual(response.status_code, 503)
        self.assertIn("PHONE_HASH_KEY", response.json()["text"])
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)

    def test_402_and_403_are_mapped_to_selected_language_messages(self):
        profile = self.create_browser_profile()
        for status, expected in ((402, 402), (403, 403)):
            with self.subTest(status=status), patch(
                "app.main.pipeline.process_audio",
                side_effect=stt.TranscriptionError("private provider detail", status_code=status),
            ):
                response = self.client.post(
                    "/api/turn",
                    data={"browser_token": profile["browser_token"], "mode": "codemix", "language": "en-IN"},
                    files={"audio": ("clip.wav", b"small fake audio", "audio/wav")},
                    headers={"X-Saakh-Language": "en-IN"},
                )
                self.assertEqual(response.status_code, expected)
                self.assertEqual(response.json()["language"], "en-IN")
                self.assertIn("Speech service", response.json()["text"])
                self.assertNotIn("private provider detail", response.text)

    def test_pin_lockout_and_delete_endpoint_remove_founder_data(self):
        profile = self.create_browser_profile()
        token = profile["browser_token"]
        founder = identity.identify_or_create("browser", browser_token=token)
        self.assertEqual(self.client.post("/api/pin", json={
            "browser_token": token, "pin": "4812",
        }).status_code, 200)
        with patch.object(identity, "PIN_LOCKOUT_MINUTES", 0):
            for _ in range(4):
                response = self.client.post("/api/delete-my-data", json={
                    "browser_token": token, "pin": "0000",
                })
                self.assertEqual(response.status_code, 403)
            response = self.client.post("/api/delete-my-data", json={
                "browser_token": token, "pin": "0000",
            })
            self.assertEqual(response.status_code, 423)
        with closing(store._connect()) as db:
            db.execute("UPDATE founders SET pin_locked_until = NULL WHERE id = ?", (founder["id"],))
        # Clear test lockout counters so the correct PIN can exercise deletion.
        store.reset_pin_failures(founder["id"])
        facts = {"sold": [{"item": "tea", "quantity": 1, "unit_price": 10}],
                 "spent": [], "owed_to_me": []}
        turn_id, _count = store.save_turn_with_entries(founder["id"], "test", "synthetic", "text", facts)
        store.save_insight(founder["id"], turn_id, {"rule": "none"}, "பதிவுகளில் பெரிய மாற்றம் தெரியவில்லை.", "ta-IN")
        deleted = self.client.post("/api/delete-my-data", json={
            "browser_token": token, "pin": "4812",
        })
        self.assertEqual(deleted.status_code, 200, deleted.text)
        with closing(store._connect()) as db:
            for table in ("turns", "entries", "insights"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        self.assertIsNone(store.get_founder(founder["id"]))

    def test_public_summary_does_not_expose_unshared_records(self):
        profile = self.create_browser_profile()
        response = self.client.get(f"/api/founders/{profile['slug']}/summary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"shared": False})

    def test_language_can_change_without_pin_and_unsupported_code_is_localized(self):
        profile = self.create_browser_profile("te-IN")
        token = profile["browser_token"]
        changed = self.client.post("/api/consent", json={
            "channel": "browser", "browser_token": token, "consent": True, "language": "en-IN",
        })
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()["language"], "en-IN")
        with patch("app.main.pipeline.process_text", return_value={
            "transcript": "తెలుగు వాక్యం", "insight": {
                "rule": "none", "text": "The records show no major change.",
                "language": "en-IN", "basis": {"rule": "none"},
            },
        }) as process:
            response = self.client.post("/api/turn_text", json={
                "transcript": "తెలుగు వాక్యం", "caller_number": "9876543210", "language": "en-IN",
            })
            self.assertEqual(response.status_code, 428)  # a different caller has not consented

        caller = self.client.post("/api/consent", json={
            "channel": "caller", "caller_number": "9876543210", "consent": True, "language": "te-IN",
        })
        self.assertEqual(caller.status_code, 200)
        with patch("app.main.pipeline.process_text", return_value={
            "transcript": "తెలుగు వాక్యం", "insight": {
                "rule": "none", "text": "The records show no major change.",
                "language": "en-IN", "basis": {"rule": "none"},
            },
        }) as process:
            response = self.client.post("/api/turn_text", json={
                "transcript": "తెలుగు వాక్యం", "caller_number": "9876543210", "language": "en-IN",
            })
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["insight"]["language"], "en-IN")
            process.assert_called_once()
            self.assertEqual(process.call_args.kwargs["language"], "en-IN")
        self.assertEqual(store.get_founder(identity.identify_or_create(
            "caller", caller_number="9876543210")["id"])["language"], "en-IN")
        unsupported = self.client.post("/api/consent", json={
            "channel": "browser", "consent": True, "language": "fr-FR",
        }, headers={"X-Saakh-Language": "en-IN"})
        self.assertEqual(unsupported.status_code, 400)
        self.assertEqual(unsupported.json()["language"], "en-IN")
        self.assertIn("not supported", unsupported.json()["text"])

    def test_audio_turn_defaults_to_saved_language_and_selected_language_overrides_it(self):
        profile = self.create_browser_profile("te-IN")
        token = profile["browser_token"]
        response_body = {
            "transcript": "తెలుగు మాట", "facts": {"sold": [], "spent": [], "owed_to_me": []},
            "insight": {"rule": "none", "text": "", "language": "", "basis": {"rule": "none"}},
            "audio_b64": "", "timings_ms": {}, "estimated_cost_inr": 1,
        }
        def localized_result(*_args, **kwargs):
            code = kwargs["language"]
            text = "నమోదుల్లో పెద్ద మార్పు కనిపించలేదు." if code == "te-IN" else "The records show no major change."
            return {**response_body, "insight": {"rule": "none", "text": text,
                    "language": code, "basis": {"rule": "none"}}}

        with patch("app.main.pipeline.process_audio", side_effect=localized_result) as process:
            response = self.client.post("/api/turn", data={"browser_token": token},
                                        files={"audio": ("clip.wav", b"wav bytes", "audio/wav")})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["insight"]["language"], "te-IN")
            self.assertEqual(process.call_args.args[2], "codemix")
            self.assertEqual(process.call_args.kwargs["language"], "te-IN")
        with patch("app.main.pipeline.process_audio", side_effect=localized_result) as process:
            response = self.client.post(
                "/api/turn", data={"browser_token": token, "language": "en-IN"},
                files={"audio": ("clip.wav", b"wav bytes", "audio/wav")},
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["insight"]["language"], "en-IN")
            self.assertEqual(process.call_args.args[2], "transcribe")
            self.assertEqual(process.call_args.kwargs["language"], "en-IN")

    def test_unsupported_language_is_rejected_on_each_language_endpoint(self):
        profile = self.create_browser_profile("te-IN")
        tests = [
            ("/api/consent", {"channel": "browser", "consent": True, "language": "fr-FR"}, None),
            ("/api/turn", {"browser_token": profile["browser_token"], "language": "fr-FR"},
             {"audio": ("clip.wav", b"wav bytes", "audio/wav")}),
            ("/api/turn_text", {"transcript": "Hello", "caller_number": "9876543210", "language": "fr-FR"}, None),
        ]
        for path, payload, files in tests:
            with self.subTest(path=path):
                request = {"data": payload} if files else {"json": payload}
                if files:
                    request["files"] = files
                response = self.client.post(path, **request,
                                            headers={"X-Saakh-Language": "te-IN"})
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["language"], "te-IN")
                self.assertRegex(response.json()["text"], r"[\u0C00-\u0C7F]")


if __name__ == "__main__":
    unittest.main()
