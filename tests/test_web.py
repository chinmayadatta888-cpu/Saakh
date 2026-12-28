import asyncio
import json
import unittest
from pathlib import Path

import httpx

from app.main import app
from app.i18n import LANGUAGES, get_string


class WebServeTests(unittest.TestCase):
    def setUp(self):
        self.loop = asyncio.new_event_loop()
        self.transport = httpx.ASGITransport(app=app)

    def tearDown(self):
        self.loop.close()

    async def _get(self, path):
        async with httpx.AsyncClient(transport=self.transport, base_url="http://testserver") as client:
            return await client.get(path)

    def get(self, path):
        return self.loop.run_until_complete(self._get(path))

    def test_root_serves_picker_and_required_phase7_controls(self):
        response = self.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        for required in (
            'data-language="ta-IN"', 'data-language="te-IN"', 'data-language="en-IN"',
            "consent-panel", "mic-button", "countdown", "fact-list", "readback-yes",
            "readback-no", "insight-text", "simulated-call-label", "Noto+Sans+Tamil",
            "Noto+Sans+Telugu", "talk-person", "settings-panel", "delete-form",
            "conversation-log", "conversation-chips",
            "undo-button", "verifier-badge", "rewrite-badge", "card-panel", "card-qr",
        ):
            with self.subTest(required=required):
                self.assertIn(required, response.text)

    def test_static_assets_and_language_dictionary_are_served(self):
        script = self.get("/web/app.js")
        styles = self.get("/web/styles.css")
        dictionary = self.get("/web/i18n.json")
        demo = self.get("/web/pushback_demo.json")
        self.assertEqual(script.status_code, 200)
        self.assertIn("encodeMono16kWav", script.text)
        self.assertIn('form.append("language", language)', script.text)
        self.assertIn("/api/converse", script.text)
        self.assertIn("ensurePushbackDemo", script.text)
        self.assertIn("PUSHBACK_DEMO_REQUESTED", script.text)
        self.assertIn("setInterval", script.text)
        self.assertEqual(styles.status_code, 200)
        self.assertIn("prefers-reduced-motion", styles.text)
        self.assertEqual(dictionary.status_code, 200)
        self.assertEqual(demo.status_code, 200)
        self.assertEqual(demo.json()["label"], "Synthetic demo data · DEMO ONLY")
        strings = dictionary.json()
        self.assertEqual(set(strings), set(LANGUAGES))
        self.assertEqual(strings["en-IN"]["simulated_call"], "SIMULATED CALL")
        keys = set(strings["ta-IN"])
        self.assertIn("offline_demo_button", keys)
        self.assertIn("demo_fallback_status", keys)
        for code in LANGUAGES:
            self.assertEqual(set(strings[code]), keys)
            self.assertTrue(all(isinstance(value, str) and value.strip() for value in strings[code].values()))
            self.assertEqual(strings[code]["consent"], get_string(code, "consent"))


if __name__ == "__main__":
    unittest.main()
