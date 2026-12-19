import unittest

from app.config import preserved_environment


class PreservedEnvironmentTests(unittest.TestCase):
    def test_short_process_hash_key_does_not_override_local_settings(self):
        configured = preserved_environment({
            "PHONE_HASH_KEY": "short",
            "SARVAM_API_KEY": "a-test-value",
        })
        self.assertNotIn("PHONE_HASH_KEY", configured)
        self.assertEqual(configured["SARVAM_API_KEY"], "a-test-value")

    def test_valid_process_hash_key_is_preserved(self):
        key = "x" * 32
        configured = preserved_environment({"PHONE_HASH_KEY": key})
        self.assertEqual(configured["PHONE_HASH_KEY"], key)


if __name__ == "__main__":
    unittest.main()
