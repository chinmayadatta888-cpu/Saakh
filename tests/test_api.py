import asyncio
import logging
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx

from app import identity, main, store, stt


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

    def create_browser_profile(self):
        response = self.client.post("/api/consent", json={"channel": "browser", "consent": True})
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

    def test_missing_phone_hash_key_has_clear_setup_message_and_creates_no_profile(self):
        with patch.dict(os.environ, {"PHONE_HASH_KEY": "too-short"}):
            response = self.client.post("/api/consent", json={
                "channel": "browser", "browser_token": identity.new_browser_token(), "consent": True,
            })
        self.assertEqual(response.status_code, 503)
        self.assertIn("PHONE_HASH_KEY", response.json()["text_en"])
        self.assertIn("PHONE_HASH_KEY", response.json()["text_ta"])
        with closing(store._connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM founders").fetchone()[0], 0)

    def test_402_and_403_are_mapped_to_bilingual_messages(self):
        profile = self.create_browser_profile()
        for status, expected in ((402, 402), (403, 403)):
            with self.subTest(status=status), patch(
                "app.main.pipeline.process_audio",
                side_effect=stt.TranscriptionError("private provider detail", status_code=status),
            ):
                response = self.client.post(
                    "/api/turn",
                    data={"browser_token": profile["browser_token"], "mode": "codemix"},
                    files={"audio": ("clip.wav", b"small fake audio", "audio/wav")},
                )
                self.assertEqual(response.status_code, expected)
                self.assertIn("text_en", response.json())
                self.assertIn("text_ta", response.json())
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
        store.save_insight(founder["id"], turn_id, {"rule": "none"}, "தமிழ்", "English")
        deleted = self.client.post("/api/delete-my-data", json={
            "browser_token": token, "pin": "4812",
        })
        self.assertEqual(deleted.status_code, 200, deleted.text)
        with closing(store._connect()) as db:
            for table in ("founders", "turns", "entries", "insights"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_public_summary_does_not_expose_unshared_records(self):
        profile = self.create_browser_profile()
        response = self.client.get(f"/api/founders/{profile['slug']}/summary")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"shared": False})


if __name__ == "__main__":
    unittest.main()
