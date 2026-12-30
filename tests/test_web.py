import asyncio
import json
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

import httpx

from app.main import app
from app.i18n import LANGUAGES, get_string


class ElementIds(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []

    def handle_starttag(self, tag, attrs):
        self.ids.extend(value for key, value in attrs if key == "id")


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
            "SIMULATED CALL · DEMO ONLY", "+91 00000 00000 · SIMULATED", "call-timer",
            "call-state", "call-start", "call-mute", "call-hold", "call-end",
            "Push-to-Send / Interrupt",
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
        self.assertIn("VAD_SILENCE_MS = 1350", script.text)
        self.assertIn("VAD_MIN_UTTERANCE_MS = 600", script.text)
        self.assertIn("VAD_MAX_UTTERANCE_MS = 30000", script.text)
        self.assertIn("startVADCapture", script.text)
        self.assertIn("getUserMedia", script.text)
        self.assertIn("class AudioQueue", script.text)
        self.assertIn("await this.playOne(chunk, generation, onStart)", script.text)
        self.assertIn("chunks_returned=", script.text)
        self.assertIn('addEventListener("ended"', script.text)
        self.assertIn("cost-counter", script.text)
        self.assertEqual(styles.status_code, 200)
        self.assertIn("prefers-reduced-motion", styles.text)
        self.assertEqual(dictionary.status_code, 200)
        self.assertEqual(demo.status_code, 200)
        self.assertEqual(demo.json()["label"], "Synthetic demo data · DEMO ONLY")
        strings = dictionary.json()
        self.assertEqual(set(strings), set(LANGUAGES))
        self.assertEqual(strings["en-IN"]["simulated_call"], "SIMULATED CALL · DEMO ONLY")
        self.assertEqual(strings["en-IN"]["phone_number"], "+91 00000 00000 · SIMULATED CALL")
        self.assertEqual(strings["en-IN"]["call_speaking"], "Saakh speaking…")
        keys = set(strings["ta-IN"])
        self.assertIn("offline_demo_button", keys)
        self.assertIn("demo_fallback_status", keys)
        for code in LANGUAGES:
            self.assertEqual(set(strings[code]), keys)
            self.assertTrue(all(isinstance(value, str) and value.strip() for value in strings[code].values()))
            self.assertEqual(strings[code]["consent"], get_string(code, "consent"))

    def test_dom_ids_and_static_event_hooks_exist(self):
        html = self.get("/").text
        script = self.get("/web/app.js").text
        parser = ElementIds()
        parser.feed(html)
        self.assertEqual(len(parser.ids), len(set(parser.ids)), "Duplicate HTML IDs")
        referenced = set(re.findall(r'\$\("([^"]+)"\)', script))
        visible_map = script.split("const visibleMap = [", 1)[1].split("];", 1)[0]
        referenced.update(re.findall(r'\["([\w-]+)",\s*"[\w-]+"\]', visible_map))
        self.assertFalse(referenced - set(parser.ids), f"Missing IDs: {referenced - set(parser.ids)}")
        self.assertIn("data-session-language", html)
        self.assertIn("data-session-language", script)
        self.assertIn("confirm-entry-strip", parser.ids)


if __name__ == "__main__":
    unittest.main()
