import unittest

from scripts.pushback_demo import LANGUAGES, build_story, load_fixture


class PushbackDemoTests(unittest.TestCase):
    def test_synthetic_credit_order_story_uses_exact_python_cash_gap(self):
        fixture = load_fixture()
        for language in LANGUAGES:
            with self.subTest(language=language):
                story = build_story(language)
                self.assertEqual(story["label"], "Synthetic demo data · DEMO ONLY")
                self.assertEqual(story["result"]["current_cash"], 500)
                self.assertEqual(story["result"]["known_expected_in_before_payment"], 1000)
                self.assertEqual(story["result"]["known_committed_out_before_payment"], 4300)
                self.assertEqual(story["result"]["proposed_cost_due_before_payment"], 3000)
                self.assertEqual(story["result"]["cash_gap"], 5800)
                self.assertTrue(story["result"]["warning"])
                self.assertEqual(story["result"]["projected_cash_after_customer_payment"], 4200)
                self.assertIn("₹5,800", story["whatsapp_draft"])
                self.assertFalse(story["saved_to_project_database"])
                self.assertEqual(fixture["languages"][language]["draft"], story["whatsapp_draft"])

    def test_fixture_is_complete_and_marked_for_offline_replay(self):
        fixture = load_fixture()
        self.assertEqual(set(fixture["languages"]), set(LANGUAGES))
        self.assertEqual(fixture["inputs"]["cash"], 500)
        self.assertEqual(fixture["inputs"]["expected_in"], 1000)
        self.assertEqual(sum(item["amount"] for item in fixture["inputs"]["existing_outflows"]), 4300)
        self.assertEqual(fixture["expected"]["cash_gap"], 5800)


if __name__ == "__main__":
    unittest.main()
