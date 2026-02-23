import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from core.observability.store import ObservabilityStore


class ObservabilityStoreTests(unittest.TestCase):
    def test_log_and_query_event_with_redaction(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "observability.db")
            store = ObservabilityStore(db_path=db_path, capture_raw=True, max_preview_chars=500, max_raw_chars=5000)
            store.log_event(
                source="llm_engine",
                event_type="llm_request_completed",
                status="ok",
                provider="codex-cli",
                model="gpt-5.3-codex",
                agent="GenesisDevAgent",
                stage="structured_edit_plan",
                correlation_id="abc123",
                patch_id="p1",
                prompt_text='Authorization: Bearer sk-secret-123\\n{"access_token":"abc","refresh_token":"def"}',
                response_text="result text",
                metadata={"chat_id": 1, "token": "sk-hidden"},
            )

            rows = store.query_events(limit=10, include_full_text=True)
            self.assertEqual(len(rows), 1)
            row = rows[0]
            self.assertEqual(row["source"], "llm_engine")
            self.assertEqual(row["event_type"], "llm_request_completed")
            self.assertIn("[REDACTED]", row.get("prompt_preview") or "")
            self.assertNotIn("sk-secret-123", row.get("prompt_preview") or "")
            self.assertEqual(row.get("response_preview"), "result text")
            self.assertIn("[REDACTED_OPENAI_KEY]", str(row.get("metadata")))

    def test_query_filters(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "observability.db")
            store = ObservabilityStore(db_path=db_path, capture_raw=False)
            store.log_event(source="dev_agent", event_type="dev_patch_started", status="start", patch_id="p1")
            store.log_event(source="dev_agent", event_type="dev_patch_completed", status="ok", patch_id="p1")
            store.log_event(source="llm_engine", event_type="llm_request_failed", status="error", error_text="timeout")

            self.assertEqual(len(store.query_events(limit=10, source="dev_agent")), 2)
            self.assertEqual(len(store.query_events(limit=10, status="error")), 1)
            self.assertEqual(len(store.query_events(limit=10, contains="timeout")), 1)


if __name__ == "__main__":
    unittest.main()

