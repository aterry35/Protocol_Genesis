from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class LedgerEvent:
    seq: int
    event_id: str
    timestamp: str
    event_type: str
    payload: Dict[str, Any]
    payload_canonical_json: str
    payload_hash: str
    prev_hash: str
    event_hash: str
    metadata_json: Optional[str] = None
