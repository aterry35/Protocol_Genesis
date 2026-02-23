import os
import tempfile
import unittest
from unittest.mock import patch

from google_client import GoogleClient


class TestGoogleClient(unittest.TestCase):
    @patch.object(GoogleClient, "authenticate")
    def test_default_paths_resolve_to_src(self, mock_authenticate):
        client = GoogleClient()
        src_dir = os.path.dirname(os.path.abspath(__file__))
        self.assertEqual(client.credentials_path, os.path.join(src_dir, "credentials.json"))
        self.assertEqual(client.token_path, os.path.join(src_dir, "token.json"))
        mock_authenticate.assert_called_once()

    def test_missing_credentials_disables_services(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            credentials_path = os.path.join(temp_dir, "missing_credentials.json")
            token_path = os.path.join(temp_dir, "missing_token.json")
            client = GoogleClient(credentials_path=credentials_path, token_path=token_path)

            self.assertIsNone(client.service_calendar)
            self.assertIsNone(client.service_gmail)


if __name__ == "__main__":
    unittest.main()
