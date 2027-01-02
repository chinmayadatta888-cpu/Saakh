import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import qrcode

from app import card_urls, identity, main, store
from app import chain
from scripts import show_card


class ApiHarness:
    def __init__(self, app):
        self.loop = asyncio.new_event_loop()
        self.transport = httpx.ASGITransport(app=app)

    async def _request(self, method, path, **kwargs):
        async with httpx.AsyncClient(transport=self.transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    def request(self, method, path, **kwargs):
        return self.loop.run_until_complete(self._request(method, path, **kwargs))

    def close(self):
        self.loop.close()


class Step5UndoAndCardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(store, "DB_PATH", Path(temp.name) / "phase5.db")
        patcher.start()
        self.addCleanup(patcher.stop)
        key_patch = patch.dict(os.environ, {"PHONE_HASH_KEY": "phase5-test-key-" * 3})
        key_patch.start()
        self.addCleanup(key_patch.stop)
        probe = patch.object(card_urls, "reachable", return_value=False)
        probe.start()
        self.addCleanup(probe.stop)
        store.init_db()
        self.client = ApiHarness(main.app)
        self.addCleanup(self.client.close)
        self.founder_id = store.get_or_create_founder("card-demo", "Demo shop", is_demo=True)
        self.founder = store.get_founder(self.founder_id)

    def save_turn(self, transcript, *, person="Private Customer", founder_id=None):
        facts = {
            "sold": [{"item": "meals", "quantity": 2, "unit_price": 50}],
            "spent": [], "owed_to_me": [{"person": person, "amount": 90}], "dues_paid": [],
        }
        return store.save_turn_with_entries(founder_id or self.founder_id, "test", transcript, "text", facts)

    def test_single_step_undo_removes_only_last_turn_and_keeps_hash_chain_valid(self):
        first_turn, _ = self.save_turn("first synthetic turn", person="Customer One")
        second_turn, second_count = self.save_turn("second synthetic turn", person="Customer Two")
        before = store.list_entries(self.founder_id)
        self.assertTrue(chain.verify_chain(before))

        result = store.undo_last_confirmed_turn(self.founder_id)
        after = store.list_entries(self.founder_id)
        self.assertTrue(result["undone"])
        self.assertEqual(result["turn_id"], second_turn)
        self.assertEqual(result["entry_count"], second_count)
        self.assertTrue(result["chain_valid"])
        self.assertTrue(chain.verify_chain(after))
        self.assertEqual({row["turn_id"] for row in after}, {first_turn})
        self.assertIsNone(store.undo_last_confirmed_turn(self.founder_id))
        self.assertEqual(len(store.list_entries(self.founder_id)), len(after))

    def test_undo_endpoint_returns_chain_status_and_is_single_use(self):
        token = identity.new_browser_token()
        profile = identity.identify_or_create(
            "browser", browser_token=token, consent=True, language="en-IN"
        )
        self.save_turn("undo endpoint turn", founder_id=profile["id"])
        response = self.client.request("POST", "/api/undo", json={"browser_token": token})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["chain_valid"])
        self.assertTrue(chain.verify_chain(store.list_entries(profile["id"])))
        second = self.client.request("POST", "/api/undo", json={"browser_token": token})
        self.assertEqual(second.status_code, 409)

    @patch("app.config.PHONE_PIN_LOGIN", True)
    def test_card_is_not_shared_until_explicit_pin_protected_toggle(self):
        token = identity.new_browser_token()
        profile = identity.identify_or_create(
            "browser", browser_token=token, consent=True, language="en-IN"
        )
        identity.set_pin(profile["id"], "4826")
        self.save_turn("private record", person="Ravi Confidential")
        off = self.client.request("GET", f"/api/card/{profile['slug']}")
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.json()["shared"])
        self.assertNotIn("Ravi Confidential", off.text)
        off_page = self.client.request("GET", f"/card/{profile['slug']}").text.lower()
        self.assertIn("not shared", off_page)
        self.assertIn("saakh is an ai assistant", off_page)

        enabled = self.client.request("POST", "/api/card/share", json={
            "browser_token": token, "pin": "4826", "shared": True,
        })
        self.assertEqual(enabled.status_code, 200, enabled.text)
        self.assertTrue(enabled.json()["shared"])

    def test_shared_card_contains_aggregates_demo_badge_and_no_counterparty_names(self):
        self.save_turn("synthetic private detail", person="Ravi Confidential")
        store.set_card_sharing(self.founder_id, True)
        response = self.client.request("GET", f"/api/card/{self.founder['slug']}")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["shared"])
        self.assertEqual(data["business_days_recorded"], 1)
        self.assertEqual(data["sales_range"], {"min": 100.0, "max": 100.0})
        self.assertEqual(data["grade_mix"], {"A": 0, "B": 0, "C": 2})
        self.assertEqual(data["hash_chain_status"], "Verified")
        self.assertTrue(data["is_demo"])
        self.assertIn("Synthetic demo data", data["demo_badge"])
        self.assertIn("DEMO ONLY", data["demo_badge"])
        self.assertNotIn("Ravi Confidential", response.text)
        self.assertNotIn("Ravi Confidential", self.client.request("GET", f"/card/{self.founder['slug']}").text)

    def test_shared_card_html_and_printable_qr_are_served(self):
        self.save_turn("synthetic card test")
        store.set_card_sharing(self.founder_id, True)
        slug = self.founder["slug"]
        page = self.client.request("GET", f"/card/{slug}")
        qr = self.client.request("GET", f"/api/card/{slug}/qr")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Saakh Card", page.text)
        self.assertIn("Saakh is an AI assistant", page.text)
        self.assertEqual(qr.status_code, 200)
        self.assertIn("image/svg+xml", qr.headers["content-type"])
        self.assertIn(b"<svg", qr.content)
        self.assertIn(f'/api/card/{slug}/qr', page.text)
        for label in ("Synthetic demo data · DEMO ONLY", "Business days recorded", "Daily sales range",
                      "Grade mix (A / B / C)", "Verified", "Private names and household details are hidden"):
            self.assertIn(label, page.text)

    def test_demo_seed_is_repeatable_and_shared(self):
        slug = show_card.seed_demo()
        card = store.public_card(slug)
        self.assertEqual(card["business_days_recorded"], show_card.DAYS)
        self.assertTrue(card["shared"])
        self.assertTrue(card["is_demo"])
        self.assertEqual(card["hash_chain_status"], "Verified")
        show_card.seed_demo()
        self.assertEqual(store.public_card(slug), card)
        page = self.client.request("GET", f"/card/{slug}")
        self.assertEqual(page.status_code, 200)
        self.assertIn("DEMO ONLY", page.text)

    def test_qr_encodes_lan_address_or_public_override(self):
        self.save_turn("synthetic QR test")
        store.set_card_sharing(self.founder_id, True)
        slug = self.founder["slug"]
        original = qrcode.QRCode.add_data
        for configured, expected in (("", f"http://192.168.1.42:8000/card/{slug}"),
                                     ("https://cards.example.org/", f"https://cards.example.org/card/{slug}")):
            with self.subTest(configured=configured), patch.dict(os.environ, {"PUBLIC_BASE_URL": configured}), \
                    patch.object(card_urls, "lan_address", return_value="192.168.1.42"), \
                    patch.object(card_urls, "reachable", return_value=True), \
                    patch.object(qrcode.QRCode, "add_data", autospec=True, side_effect=original) as add_data:
                response = self.client.request("GET", f"/api/card/{slug}/qr")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(add_data.call_args.args[1], expected)
                page = self.client.request("GET", f"/card/{slug}")
                self.assertIn(expected, page.text)
                self.assertIn("QR address:", page.text)
                card = self.client.request("GET", f"/api/card/{slug}").json()
                self.assertEqual(card["card_url"], expected)

    def test_explicit_localhost_is_allowed_but_never_detected(self):
        with patch.dict(os.environ, {"PUBLIC_BASE_URL": "http://localhost:8000"}):
            self.assertEqual(card_urls.public_base(), "http://localhost:8000")
        with patch.dict(os.environ, {"PUBLIC_BASE_URL": ""}):
            with self.assertRaises(ValueError):
                card_urls.public_base(lan_ip="127.0.0.1")

    def test_localized_simulator_labels_are_explicitly_marked(self):
        import json
        translations = json.loads((Path(__file__).parents[1] / "web" / "i18n.json").read_text(encoding="utf-8"))
        for language in ("ta-IN", "te-IN", "en-IN"):
            with self.subTest(language=language):
                self.assertIn("SIMULATED", translations[language]["simulated_call"])


if __name__ == "__main__":
    unittest.main()
