import json
import os
import unittest
from pathlib import Path

from app.extract import extract, validate_facts

CASES_PATH = Path(__file__).parent / "data" / "extraction_cases.json"


def load_cases():
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


class ExtractionCaseTests(unittest.TestCase):
    def test_fixture_structure(self):
        cases = load_cases()
        self.assertIsInstance(cases, list)
        if not cases:
            self.skipTest("Original 15 cases are unavailable. Add them to extraction_cases.json.")
        self.assertEqual(len(cases), 15)
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(set(case), {"transcript", "expected"})
                self.assertIsInstance(case["transcript"], str)
                self.assertTrue(case["transcript"].strip())
                validate_facts(case["expected"])

    @unittest.skipUnless(os.environ.get("RUN_LIVE") == "1", "Live Sarvam tests are disabled.")
    def test_live_extraction_cases(self):
        cases = load_cases()
        if not cases:
            self.skipTest("Original extraction cases are unavailable.")
        for index, case in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual(extract(case["transcript"]), case["expected"])


if __name__ == "__main__":
    unittest.main()
