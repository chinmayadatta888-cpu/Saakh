import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from app.extract import ExtractionError, extract, extract_with_usage, validate_facts

FACTS = {"sold": [{"item": "tea", "quantity": 2, "unit_price": 10}],
         "spent": [], "owed_to_me": [], "dues_paid": []}


def response(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def client_with(*responses):
    completion = Mock(side_effect=responses)
    return SimpleNamespace(chat=SimpleNamespace(completions=completion)), completion


class ExtractionValidationTests(unittest.TestCase):
    def test_valid_output_needs_one_request(self):
        client, completion = client_with(response(json.dumps(FACTS)))
        self.assertEqual(extract("Two tea at ten", client=client), FACTS)
        self.assertEqual(completion.call_count, 1)

    def test_invalid_json_and_schema_are_retried_once(self):
        for invalid in ("not JSON", '{"sold": []}', None):
            with self.subTest(invalid=invalid):
                client, completion = client_with(response(invalid), response(json.dumps(FACTS)))
                self.assertEqual(extract("Two tea at ten", client=client), FACTS)
                self.assertEqual(completion.call_count, 2)

    def test_usage_includes_retried_extraction_calls(self):
        client, completion = client_with(response("not JSON"), response(json.dumps(FACTS)))
        facts, usage = extract_with_usage("Two tea at ten", client=client)
        self.assertEqual(facts, FACTS)
        self.assertEqual(completion.call_count, 2)
        self.assertEqual(usage["calls"], 2)
        self.assertEqual(usage["retries"], 1)
        self.assertGreater(usage["input_tokens"], 0)

    def test_two_invalid_outputs_raise_friendly_error(self):
        client, completion = client_with(response("invalid"), response('{"sold": []}'))
        with self.assertRaisesRegex(ExtractionError, "Please try again"):
            extract("Synthetic", client=client)
        self.assertEqual(completion.call_count, 2)

    def test_schema_rejects_wrong_types_missing_and_extra_fields(self):
        for facts in (
            [], {"sold": []}, {**FACTS, "extra": []},
            {**FACTS, "sold": [{"item": "tea", "quantity": True, "unit_price": 10}]},
            {**FACTS, "sold": [{"item": "tea", "quantity": float("nan"), "unit_price": 10}]},
            {**FACTS, "sold": [{"item": "tea", "quantity": 1}]},
        ):
            with self.subTest(facts=facts), self.assertRaises(ValueError):
                validate_facts(facts)

    def test_provider_errors_are_not_retried_as_invalid_output(self):
        client, completion = client_with()
        completion.side_effect = RuntimeError("service unavailable")
        with self.assertRaisesRegex(RuntimeError, "service unavailable"):
            extract("Synthetic", client=client)
        self.assertEqual(completion.call_count, 1)


if __name__ == "__main__":
    unittest.main()
