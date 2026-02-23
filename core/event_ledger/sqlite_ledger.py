from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .event import LedgerEvent
from .ledger import EventLedger

MAX_PAYLOAD_BYTES = 65535
REDACTION_DENYLIST = {
    "access_token",
    "refresh_token",
    "api_key",
    "authorization",
    "password",
    "secret",
    "token",
}


def default_event_ledger_db_path() -> str:
    explicit = os.getenv("GENESIS_EVENT_LEDGER_DB_PATH")
    if explicit:
        return os.path.expanduser(explicit)
    core_dir = os.getenv("GENESIS_CORE_DIR")
    if core_dir:
        return os.path.join(os.path.expanduser(core_dir), "events.db")
    genesis_home = os.getenv("GENESIS_HOME", "~/.genesis")
    return os.path.join(os.path.expanduser(genesis_home), "core", "events.db")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _redact_value(value: Any) -> Any:
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for key, item in value.items():
            if str(key).lower() in REDACTION_DENYLIST:
                out[key] = "[REDACTED]"
            else:
                out[key] = _redact_value(item)
        return out
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def canonicalize_payload(payload: Dict[str, Any]) -> str:
    redacted = _redact_value(payload)
    canonical = json.dumps(redacted, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    size = len(canonical.encode("utf-8"))
    if size > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Payload exceeds {MAX_PAYLOAD_BYTES} bytes after canonicalization/redaction.")
    return canonical


class SqliteEventLedger(EventLedger):
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = os.path.expanduser(db_path or default_event_ledger_db_path())
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._bootstrap_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _bootstrap_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL UNIQUE,
                    timestamp TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_canonical_json TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    event_hash TEXT NOT NULL UNIQUE,
                    metadata_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_event_type_seq ON events(event_type, seq DESC)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_timestamp ON events(timestamp)")
            conn.commit()

    def append(
        self,
        *,
        event_type: str,
        payload: Dict[str, Any],
        timestamp: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> LedgerEvent:
        if not event_type or not isinstance(event_type, str):
            raise ValueError("event_type must be a non-empty string.")
        ts = timestamp or _utc_now_iso()
        eid = event_id or str(uuid.uuid4())
        canonical = canonicalize_payload(payload)
        payload_hash = _sha256_text(canonical)

        with self._connect() as conn:
            prev_row = conn.execute(
                "SELECT event_hash FROM events ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = str(prev_row["event_hash"]) if prev_row else ""
            chain_material = "|".join([prev_hash, eid, ts, event_type, payload_hash])
            event_hash = _sha256_text(chain_material)
            conn.execute(
                """
                INSERT INTO events (
                    event_id, timestamp, event_type,
                    payload_canonical_json, payload_hash, prev_hash, event_hash, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (eid, ts, event_type, canonical, payload_hash, prev_hash, event_hash),
            )
            row = conn.execute(
                "SELECT * FROM events WHERE event_id = ?",
                (eid,),
            ).fetchone()
            conn.commit()
        if row is None:
            raise RuntimeError("Failed to read appended event.")
        return self._row_to_event(row)

    def get(self, event_id: str) -> Optional[LedgerEvent]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        return self._row_to_event(row) if row is not None else None

    def query(self, *, event_type: Optional[str] = None, limit: int = 100) -> List[LedgerEvent]:
        if limit <= 0:
            return []
        sql = "SELECT * FROM events"
        params: List[Any] = []
        if event_type:
            sql += " WHERE event_type = ?"
            params.append(event_type)
        sql += " ORDER BY seq DESC LIMIT ?"
        params.append(int(limit))
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._row_to_event(row) for row in rows]

    def _row_to_event(self, row: sqlite3.Row) -> LedgerEvent:
        payload = json.loads(str(row["payload_canonical_json"]))
        return LedgerEvent(
            seq=int(row["seq"]),
            event_id=str(row["event_id"]),
            timestamp=str(row["timestamp"]),
            event_type=str(row["event_type"]),
            payload=payload,
            payload_canonical_json=str(row["payload_canonical_json"]),
            payload_hash=str(row["payload_hash"]),
            prev_hash=str(row["prev_hash"]),
            event_hash=str(row["event_hash"]),
            metadata_json=str(row["metadata_json"]) if row["metadata_json"] is not None else None,
        )
