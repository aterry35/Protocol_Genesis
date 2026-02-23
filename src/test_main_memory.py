import os
import tempfile
import unittest
from unittest.mock import patch

import main


class MockLLM:
    def __init__(self, **kwargs):
        self.provider = kwargs.get("provider", "gemini")
        self.model = kwargs.get("model", "gemini-2.0-flash-001")

    def generate_response(self, prompt, user_message):
        return '{"status":"NO_UPDATE"}'

    def get_last_usage(self):
        return {}


class MockGoogle:
    def __init__(self, **kwargs):
        pass

    def get_upcoming_events(self):
        return "No upcoming events found."

    def get_unread_emails(self):
        return "No unread messages."


class MockFileTools:
    def __init__(self, **kwargs):
        pass

    def find_file(self, filename):
        return []

    def is_path_allowed(self, path):
        return True


class TestMainMemory(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = self.temp_dir.name

        self.roles_dir = os.path.join(root, "roles")
        self.memory_dir = os.path.join(root, "memory")
        self.logs_dir = os.path.join(root, "logs")
        os.makedirs(self.roles_dir, exist_ok=True)
        os.makedirs(self.memory_dir, exist_ok=True)
        os.makedirs(self.logs_dir, exist_ok=True)

        with open(os.path.join(self.roles_dir, "coordinator.md"), "w", encoding="utf-8") as f:
            f.write("coordinator")
        with open(os.path.join(self.roles_dir, "shadow.md"), "w", encoding="utf-8") as f:
            f.write("shadow")
        with open(os.path.join(self.roles_dir, "sysadmin.md"), "w", encoding="utf-8") as f:
            f.write("sysadmin")
        with open(os.path.join(self.roles_dir, "concierge.md"), "w", encoding="utf-8") as f:
            f.write("concierge")

        self.patches = [
            patch.object(main, "roles_dir", self.roles_dir),
            patch.object(main, "memory_dir", self.memory_dir),
            patch.object(main, "logs_dir", self.logs_dir),
            patch.object(main, "chat_history_file", os.path.join(self.logs_dir, "chat_history.txt")),
            patch.object(main, "file_audit_file", os.path.join(self.logs_dir, "file_access_audit.log")),
            patch.object(main, "session_file", os.path.join(self.memory_dir, "session.json")),
            patch.object(main, "shadow_state_file", os.path.join(self.memory_dir, "shadow_state.json")),
            patch.object(main, "user_memory_file", os.path.join(self.memory_dir, "user_psychology.json")),
            patch.object(main, "LLMClient", MockLLM),
            patch.object(main, "GoogleClient", MockGoogle),
            patch.object(main, "FileTools", MockFileTools),
        ]
        for active_patch in self.patches:
            active_patch.start()

        self.system = main.AgentSystem("gemini", "dummy", "dummy")

    def tearDown(self):
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.temp_dir.cleanup()

    def test_shadow_update_persists_memory(self):
        update = {
            "status": "UPDATE",
            "preferences_to_add": ["Likes salads"],
            "facts_to_add": ["Has a meeting every Monday"],
            "notes_to_add": ["Prefers concise reminders"],
            "urgent_actions": [],
        }
        changed = self.system._apply_shadow_update(update)
        self.assertTrue(changed)

        memory_payload = self.system.load_user_memory()
        self.assertIn("Likes salads", memory_payload["preferences"])
        self.assertIn("Has a meeting every Monday", memory_payload["facts"])
        self.assertIn("Prefers concise reminders", memory_payload["notes"])
        self.assertIn("version", memory_payload)

    def test_shadow_update_parser_handles_no_update(self):
        parsed = self.system._parse_shadow_update("NO_UPDATE")
        self.assertEqual(parsed["status"], "NO_UPDATE")
        self.assertFalse(parsed["preferences_to_add"])


if __name__ == "__main__":
    unittest.main()
