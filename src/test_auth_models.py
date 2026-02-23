import unittest

from auth.models import extract_model_ids


class TestAuthModelsParsing(unittest.TestCase):
    def test_extract_model_ids_success(self):
        payload = {
            "data": [
                {"id": "gpt-5.3-codex"},
                {"id": "gpt-5.2"},
                {"id": "gpt-5.3-codex"},  # duplicate should be deduped
            ]
        }
        self.assertEqual(extract_model_ids(payload), ["gpt-5.3-codex", "gpt-5.2"])

    def test_extract_model_ids_resilient_to_missing_fields(self):
        payload = {
            "object": "list",
            "data": [
                {"object": "model"},
                {"id": ""},
                "not-an-object",
                {"id": "gpt-4.1-mini"},
                {"id": None},
            ],
        }
        self.assertEqual(extract_model_ids(payload), ["gpt-4.1-mini"])

    def test_extract_model_ids_handles_nonstandard_payload(self):
        self.assertEqual(extract_model_ids({"data": {}}), [])
        self.assertEqual(extract_model_ids({}), [])
        self.assertEqual(extract_model_ids(None), [])


if __name__ == "__main__":
    unittest.main()

