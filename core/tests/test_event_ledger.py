import os
import shutil
import tempfile
import unittest

from core.event_ledger.sqlite_ledger import MAX_PAYLOAD_BYTES, SqliteEventLedger, default_event_ledger_db_path


class EventLedgerTests(unittest.TestCase):
    def test_default_path_uses_env_overrides(self):
        original = os.environ.get("GENESIS_EVENT_LEDGER_DB_PATH")
        try:
            os.environ["GENESIS_EVENT_LEDGER_DB_PATH"] = "~/custom-events.db"
            self.assertTrue(default_event_ledger_db_path().endswith("custom-events.db"))
        finally:
            if original is None:
                os.environ.pop("GENESIS_EVENT_LEDGER_DB_PATH", None)
            else:
                os.environ["GENESIS_EVENT_LEDGER_DB_PATH"] = original

    def test_bootstrap_append_get_query_and_hash_chain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = os.path.join(temp_dir, "events.db")
            ledger = SqliteEventLedger(db_path=db_path)
            ledger._bootstrap_schema()  # idempotent bootstrap
            first = ledger.append(
                event_type="message_received",
                payload={"text": "hello", "access_token": "secret-1"},
                timestamp="2026-02-23T00:00:00+00:00",
                event_id="e1",
            )
            second = ledger.append(
                event_type="message_received",
                payload={"text": "world", "nested": {"password": "secret-2"}},
                timestamp="2026-02-23T00:00:01+00:00",
                event_id="e2",
            )
            fetched = ledger.get("e1")
            self.assertIsNotNone(fetched)
            self.assertEqual(fetched.event_id, "e1")
            self.assertEqual(fetched.payload["access_token"], "[REDACTED]")
            self.assertEqual(second.prev_hash, first.event_hash)

            results = ledger.query(event_type="message_received", limit=10)
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0].event_id, "e2")

    def test_payload_size_limit_enforced(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            ledger = SqliteEventLedger(db_path=os.path.join(temp_dir, "events.db"))
            too_large = "x" * (MAX_PAYLOAD_BYTES + 10)
            with self.assertRaises(ValueError):
                ledger.append(event_type="big_payload", payload={"blob": too_large})


if __name__ == "__main__":
    unittest.main()
