import unittest

from auth.pkce import build_code_challenge, generate_code_verifier, generate_pkce_pair


class TestPKCE(unittest.TestCase):
    def test_generate_code_verifier_length(self):
        verifier = generate_code_verifier(64)
        self.assertEqual(len(verifier), 64)

    def test_generate_code_verifier_rejects_short(self):
        with self.assertRaises(ValueError):
            generate_code_verifier(10)

    def test_build_code_challenge_rfc_example(self):
        verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
        challenge = build_code_challenge(verifier)
        self.assertEqual(challenge, "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")

    def test_generate_pkce_pair(self):
        verifier, challenge = generate_pkce_pair()
        self.assertTrue(43 <= len(verifier) <= 128)
        self.assertTrue(challenge)
        self.assertNotIn("=", challenge)


if __name__ == "__main__":
    unittest.main()

