import json
import os
import unittest
from pathlib import Path

from app.extract import extract, validate_facts

CASES_PATH = Path(__file__).parent / "data" / "extraction_cases.json"


def load_data():
    return json.loads(CASES_PATH.read_text(encoding="utf-8"))


def all_cases(data):
    cases = list(data["original_cases"])
    for language_cases in data["synthetic_cases"].values():
        cases.extend(language_cases)
    return cases


class ExtractionCaseTests(unittest.TestCase):
    def test_original_gap_is_documented_and_ten_synthetic_cases_are_valid(self):
        data = load_data()
        self.assertEqual(data["original_cases"], [])
        self.assertIn("15 handoff-guide cases", data["original_cases_note"])
        self.assertEqual(set(data["synthetic_cases"]), {"te-IN", "en-IN"})
        self.assertEqual(len(data["synthetic_cases"]["te-IN"]), 5)
        self.assertEqual(len(data["synthetic_cases"]["en-IN"]), 5)
        self.assertIn("invented", data["synthetic_cases_note"])
        for language, cases in data["synthetic_cases"].items():
            for case in cases:
                with self.subTest(language=language, transcript=case["transcript"]):
                    self.assertEqual(set(case), {"transcript", "expected"})
                    self.assertTrue(case["transcript"].strip())
                    validate_facts(case["expected"])

    @unittest.skipUnless(os.environ.get("RUN_LIVE") == "1", "Live Sarvam tests are disabled.")
    def test_live_extraction_cases(self):
        data = load_data()
        cases = all_cases(data)
        for index, case in enumerate(cases):
            with self.subTest(case=index):
                self.assertEqual(extract(case["transcript"]), case["expected"])


if __name__ == "__main__":
    unittest.main()
