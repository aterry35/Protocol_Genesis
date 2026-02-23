from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


DEFAULT_PREVIEW_CHARS = 400
DEFAULT_RAW_CHARS = 10_000


def default_observability_db_path() -> str:
    explicit = (os.getenv("GENESIS_OBSERVABILITY_DB_PATH") or "").strip()
    if explicit:
        return os.path.expanduser(explicit)
    genesis_home = os.path.expanduser(os.getenv("GENESIS_HOME", "~/.genesis"))
    return os.path.join(genesis_home, "core", "observability.db")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class ObservabilityStore:
    def __init__(
        self,
        db_path: Optional[str] = None,
        *,
        capture_raw: Optional[bool] = None,
        max_preview_chars: int = DEFAULT_PREVIEW_CHARS,
        max_raw_chars: int = DEFAULT_RAW_CHARS,
    ):
        self.db_path = os.path.abspath(os.path.expanduser(db_path or default_observability_db_path()))
        self.max_preview_chars = max(64, int(max_preview_chars))
        self.max_raw_chars = max(256, int(max_raw_chars))
        if capture_raw is None:
            raw_flag = (os.getenv("GENESIS_OBSERVABILITY_CAPTURE_RAW", "0") or "0").strip().lower()
            self.capture_raw = raw_flag in {"1", "true", "yes", "on"}
        else:
            self.capture_raw = bool(capture_raw)
        self._init_lock = threading.Lock()
        self._initialized = False

    def log_event(
        self,
        *,
        source: str,
        event_type: str,
        status: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        agent: Optional[str] = None,
        stage: Optional[str] = None,
        correlation_id: Optional[str] = None,
        patch_id: Optional[str] = None,
        chat_id: Optional[int] = None,
        user_id: Optional[int] = None,
        duration_ms: Optional[int] = None,
        prompt_text: Optional[str] = None,
        response_text: Optional[str] = None,
        error_text: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            self._ensure_initialized()
            prompt_preview = self._sanitize_text(prompt_text, max_chars=self.max_preview_chars) if prompt_text else None
            response_preview = (
                self._sanitize_text(response_text, max_chars=self.max_preview_chars) if response_text else None
            )
            prompt_full = (
                self._sanitize_text(prompt_text, max_chars=self.max_raw_chars) if (self.capture_raw and prompt_text) else None
            )
            response_full = (
                self._sanitize_text(response_text, max_chars=self.max_raw_chars)
                if (self.capture_raw and response_text)
                else None
            )
            error_sanitized = self._sanitize_text(error_text, max_chars=self.max_preview_chars) if error_text else None
            metadata_json = self._encode_metadata(metadata)

            with closing(self._connect()) as conn:
                conn.execute(
                    """
                    INSERT INTO events (
                        ts_utc, source, event_type, status,
                        provider, model, agent, stage,
                        correlation_id, patch_id, chat_id, user_id,
                        duration_ms, prompt_preview, response_preview,
                        prompt_text, response_text, error_text, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _utc_iso(),
                        str(source or "unknown"),
                        str(event_type or "event"),
                        status,
                        provider,
                        model,
                        agent,
                        stage,
                        correlation_id,
                        patch_id,
                        str(chat_id) if chat_id is not None else None,
                        str(user_id) if user_id is not None else None,
                        int(duration_ms) if duration_ms is not None else None,
                        prompt_preview,
                        response_preview,
                        prompt_full,
                        response_full,
                        error_sanitized,
                        metadata_json,
                    ),
                )
                conn.commit()
        except Exception:
            # Observability must never break runtime flows.
            return

    def query_events(
        self,
        *,
        limit: int = 100,
        source: Optional[str] = None,
        event_type: Optional[str] = None,
        status: Optional[str] = None,
        contains: Optional[str] = None,
        include_full_text: bool = False,
    ) -> List[Dict[str, Any]]:
        self._ensure_initialized()
        limit = max(1, min(int(limit), 500))

        where: List[str] = []
        params: List[Any] = []
        if source:
            where.append("source = ?")
            params.append(source)
        if event_type:
            where.append("event_type = ?")
            params.append(event_type)
        if status:
            where.append("status = ?")
            params.append(status)
        if contains:
            like = f"%{contains}%"
            where.append(
                "(COALESCE(prompt_preview,'') LIKE ? OR COALESCE(response_preview,'') LIKE ? OR COALESCE(error_text,'') LIKE ?)"
            )
            params.extend([like, like, like])

        columns = [
            "id",
            "ts_utc",
            "source",
            "event_type",
            "status",
            "provider",
            "model",
            "agent",
            "stage",
            "correlation_id",
            "patch_id",
            "chat_id",
            "user_id",
            "duration_ms",
            "prompt_preview",
            "response_preview",
            "error_text",
            "metadata_json",
        ]
        if include_full_text:
            columns.extend(["prompt_text", "response_text"])

        sql = f"SELECT {', '.join(columns)} FROM events"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)

        with closing(self._connect()) as conn:
            rows = conn.execute(sql, params).fetchall()

        output: List[Dict[str, Any]] = []
        for row in rows:
            record = dict(row)
            metadata_raw = record.get("metadata_json")
            if isinstance(metadata_raw, str) and metadata_raw:
                try:
                    record["metadata"] = json.loads(metadata_raw)
                except json.JSONDecodeError:
                    record["metadata"] = {"_raw": metadata_raw}
            else:
                record["metadata"] = {}
            record.pop("metadata_json", None)
            output.append(record)
        return output

    def summarize(self, *, limit: int = 200) -> Dict[str, Any]:
        self._ensure_initialized()
        with closing(self._connect()) as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0])
            recent = conn.execute(
                """
                SELECT source, event_type, status, COUNT(*) AS c
                FROM events
                GROUP BY source, event_type, status
                ORDER BY c DESC
                LIMIT ?
                """,
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return {
            "total_events": total,
            "breakdown": [dict(row) for row in recent],
        }

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            self._chmod_dir(os.path.dirname(self.db_path))
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts_utc TEXT NOT NULL,
                        source TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        status TEXT,
                        provider TEXT,
                        model TEXT,
                        agent TEXT,
                        stage TEXT,
                        correlation_id TEXT,
                        patch_id TEXT,
                        chat_id TEXT,
                        user_id TEXT,
                        duration_ms INTEGER,
                        prompt_preview TEXT,
                        response_preview TEXT,
                        prompt_text TEXT,
                        response_text TEXT,
                        error_text TEXT,
                        metadata_json TEXT
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(id DESC)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_source ON events(source)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_type ON events(event_type)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_status ON events(status)")
                conn.commit()
            self._chmod_file(self.db_path)
            self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=2.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _encode_metadata(self, metadata: Optional[Dict[str, Any]]) -> Optional[str]:
        if not metadata:
            return None
        try:
            sanitized = self._sanitize_value(metadata)
            return json.dumps(sanitized, sort_keys=True, ensure_ascii=False)
        except Exception:
            return json.dumps({"_error": "metadata_encode_failed"})

    def _sanitize_value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._sanitize_text(value, max_chars=self.max_raw_chars)
        if isinstance(value, dict):
            return {str(k): self._sanitize_value(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._sanitize_value(v) for v in value]
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return self._sanitize_text(str(value), max_chars=self.max_preview_chars)

    def _sanitize_text(self, text: Optional[str], *, max_chars: int) -> Optional[str]:
        if text is None:
            return None
        value = str(text).replace("\x00", "")
        patterns = [
            (r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+", r"\1[REDACTED]"),
            (r"\bsk-[A-Za-z0-9\-_]+\b", "[REDACTED_OPENAI_KEY]"),
            (r"(?i)(refresh_token\s*[:=]\s*[\"']?)[^\"'\s]+", r"\1[REDACTED]"),
            (r"(?i)(access_token\s*[:=]\s*[\"']?)[^\"'\s]+", r"\1[REDACTED]"),
            (r"(?i)(api[_-]?key\s*[:=]\s*[\"']?)[^\"'\s]+", r"\1[REDACTED]"),
            (r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9._-]+\.[A-Za-z0-9._-]+\b", "[REDACTED_JWT]"),
        ]
        for pattern, replacement in patterns:
            value = re.sub(pattern, replacement, value)
        if len(value) > max_chars:
            value = value[:max_chars] + "...[truncated]"
        return value

    @staticmethod
    def _chmod_file(path: str) -> None:
        try:
            if os.path.exists(path):
                os.chmod(path, 0o600)
        except OSError:
            return

    @staticmethod
    def _chmod_dir(path: str) -> None:
        try:
            if os.path.isdir(path):
                os.chmod(path, 0o700)
        except OSError:
            return
