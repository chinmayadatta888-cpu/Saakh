import asyncio
import json
import re
import shutil
import subprocess
import unittest
from html.parser import HTMLParser
from pathlib import Path

import httpx

from app.main import app
from app.i18n import LANGUAGES, get_string

WEB = Path(__file__).resolve().parents[1] / "web"


class Shell(HTMLParser):
    """Collects ids, i18n keys and any literal text written into the markup."""

    def __init__(self):
        super().__init__()
        self.ids = []
        self.keys = set()
        self.screens = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name == "id":
                self.ids.append(value)
            elif name in ("data-i18n", "data-i18n-aria", "data-i18n-alt", "data-i18n-title"):
                self.keys.add(value)
            elif name == "data-name":
                self.screens.append(value)

    def handle_data(self, data):
        if any(character.isalpha() for character in data):
            self.text.append(data.strip())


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

    def shell(self):
        response = self.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        parser = Shell()
        parser.feed(response.text)
        return response.text, parser

    def test_every_simulated_screen_is_labelled(self):
        html = self.get("/").text
        for screen, label in (("home", "demo_only_badge"), ("messages", "sms_label"), ("thread", "sms_label"), ("phone", "simulated_call"),
                              ("contact", "simulated_call"), ("call", "simulated_call"), ("settings", "demo_only_badge")):
            part = html.split(f'data-name="{screen}"')[1].split("</section>")[0]
            self.assertIn(f'data-i18n="{label}"', part, screen)
            self.assertNotIn("hidden", part.split(f'data-i18n="{label}"')[1].split(">")[0], screen)
        texts = json.loads(self.get("/web/i18n.json").text)
        for language, words in texts.items():
            self.assertRegex(words["simulated_call"] + words["sms_label"], "SIMULATED.*SIMULATED", language)

    def test_root_serves_the_phone_shell(self):
        html, parser = self.shell()
        self.assertEqual(
            set(parser.screens),
            {"home", "messages", "thread", "card", "settings", "business", "phone", "contact", "consent", "call", "privacy", "demo"},
        )
        for required in ("language-picker", "device", "clock", "app-grid", "dock", "keypad",
                         "call-button", "agree-consent", "call-mute", "call-hold", "call-speaker",
                         "call-keypad", "call-end", "talk-button", "delete-form", "pin-form", "card-qr"):
            with self.subTest(required=required):
                self.assertIn(required, parser.ids)
        self.assertIn("Noto+Sans+Tamil", html)
        self.assertIn("Noto+Sans+Telugu", html)
        self.assertEqual(len(parser.ids), len(set(parser.ids)), "Duplicate HTML IDs")

    def test_markup_has_no_hardcoded_wording(self):
        _, parser = self.shell()
        # Only the brand in <title> is literal; it is replaced from i18n.json on load.
        self.assertEqual(parser.text, ["Saakh"])

    def test_voice_detector_is_self_hosted_with_browser_safe_types(self):
        for name, kind in (("ort.wasm.min.js", "text/javascript"), ("silero_vad_v5.onnx", ""),
                           ("ort-wasm-simd-threaded.mjs", "text/javascript"),
                           ("ort-wasm-simd-threaded.wasm", "application/wasm")):
            with self.subTest(name=name):
                response = self.get(f"/web/vendor/vad/{name}")
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.headers.get("content-type", "").startswith(kind))
        for name in ("app.js", "audio.js", "turn.js", "mic-worklet.js"):
            self.assertNotIn("https://", self.get(f"/web/{name}").text)

    def test_turn_taking_state_machine(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node is not installed.")
        result = subprocess.run([node, "--test", str(WEB.parent / "tests" / "turn.test.js")],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:])

    def test_assets_load_and_voice_modules_are_kept(self):
        for path in ("/web/app.js", "/web/audio.js", "/web/turn.js", "/web/mic-worklet.js", "/web/styles.css", "/web/i18n.json",
                     "/web/pushback_demo.json"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 200)
        audio = self.get("/web/audio.js").text
        for required in ("encodeMono16kWav", "createVad", "audioWorklet", "openMicrophone", "createReplyPlayer"):
            self.assertIn(required, audio)
        script = self.get("/web/app.js").text
        self.assertIn("/api/converse/stream", script)
        self.assertIn("/api/transcribe", script)
        for constraint in ("echoCancellation: true", "noiseSuppression: true", "autoGainControl: true"):
            self.assertIn(constraint, script)
        self.assertIn('form.append("language", language)', script)
        self.assertIn("getUserMedia", script)
        self.assertEqual(self.get("/web/pushback_demo.json").json()["label"],
                         "Synthetic demo data · DEMO ONLY")

    def test_i18n_keys_are_identical_across_languages(self):
        strings = self.get("/web/i18n.json").json()
        self.assertEqual(set(strings), set(LANGUAGES))
        keys = set(strings["en-IN"])
        for code in LANGUAGES:
            with self.subTest(language=code):
                self.assertEqual(set(strings[code]), keys)
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in strings[code].values()))
                self.assertEqual(strings[code]["consent"], get_string(code, "consent"))
        # json silently keeps the last of two duplicate keys.
        pairs = json.loads((WEB / "i18n.json").read_text(encoding="utf-8"), object_pairs_hook=list)
        for code, entries in pairs:
            names = [name for name, _ in entries]
            self.assertEqual(len(names), len(set(names)), code)

    def test_every_referenced_string_and_id_exists(self):
        _, parser = self.shell()
        script = self.get("/web/app.js").text
        strings = self.get("/web/i18n.json").json()["en-IN"]
        keys = parser.keys | set(re.findall(r'\bsay\("(\w+)"', script))
        self.assertFalse(keys - set(strings), f"Missing strings: {keys - set(strings)}")
        referenced = set(re.findall(r'\$\("([\w-]+)"\)', script))
        self.assertFalse(referenced - set(parser.ids), f"Missing IDs: {referenced - set(parser.ids)}")


if __name__ == "__main__":
    unittest.main()
