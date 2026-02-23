import os
import stat
import tempfile
import unittest

from auth.providers.base import TokenSet
from auth.store import AuthStore


class TestAuthStore(unittest.TestCase):
    def test_store_roundtrip_and_permissions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            store = AuthStore(genesis_home=temp_dir)
            tokens = TokenSet(
                access_token="access-token",
                refresh_token="refresh-token",
                expires_at=1700000000,
            )
            store.upsert_oauth_profile(
                profile_name="openai-codex",
                provider_name="openai-codex",
                provider_config={
                    "authorization_url": "https://auth.example.test/authorize",
                    "token_url": "https://auth.example.test/token",
                    "client_id": "client-123",
                    "redirect_uri": "http://localhost:8765/callback",
                    "scopes": ["openid", "offline_access"],
                },
                tokens=tokens,
            )

            profile = store.get_profile("openai-codex")
            self.assertIsNotNone(profile)
            self.assertEqual(profile["provider"], "openai-codex")
            self.assertEqual(profile["tokens"]["refresh_token"], "refresh-token")

            mode = stat.S_IMODE(os.stat(store.store_path).st_mode)
            self.assertEqual(mode, 0o600)


if __name__ == "__main__":
    unittest.main()

