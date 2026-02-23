import unittest

from auth.callback import parse_oauth_callback_url


class TestOAuthCallbackParsing(unittest.TestCase):
    def test_extracts_code_and_state_from_query(self):
        parsed = parse_oauth_callback_url(
            "http://localhost:8765/callback?code=abc123&state=nonce-1",
            expected_state="nonce-1",
        )
        self.assertEqual(parsed.code, "abc123")
        self.assertEqual(parsed.state, "nonce-1")

    def test_rejects_state_mismatch(self):
        with self.assertRaises(ValueError):
            parse_oauth_callback_url(
                "http://localhost:8765/callback?code=abc123&state=bad",
                expected_state="expected",
            )

    def test_rejects_missing_code(self):
        with self.assertRaises(ValueError):
            parse_oauth_callback_url(
                "http://localhost:8765/callback?state=nonce-1",
                expected_state="nonce-1",
            )


if __name__ == "__main__":
    unittest.main()

