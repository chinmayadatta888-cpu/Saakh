import asyncio
import unittest

import httpx

from app.main import app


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

    def test_root_serves_call_page_with_required_content(self):
        response = self.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        for required in (
            "SIMULATED CALL",
            "I am an AI",
            "Yes, I agree",
            "Start talking",
            "00:30",
            "Did I hear these business details correctly?",
            "Talk to a person",
            "Noto+Sans+Tamil",
            "Delete my data",
            "Details",
        ):
            with self.subTest(required=required):
                self.assertIn(required, response.text)

    def test_static_javascript_and_styles_are_served(self):
        script = self.get("/web/app.js")
        styles = self.get("/web/styles.css")
        self.assertEqual(script.status_code, 200)
        self.assertIn("encodeMono16kWav", script.text)
        self.assertIn('form.append("mode", "codemix")', script.text)
        self.assertEqual(styles.status_code, 200)
        self.assertIn("prefers-reduced-motion", styles.text)


if __name__ == "__main__":
    unittest.main()
