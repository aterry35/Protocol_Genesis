from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

STATUS_PENDING = "PENDING"
STATUS_GRANTED = "GRANTED"
STATUS_DENIED = "DENIED"
STATUS_EXPIRED = "EXPIRED"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _canonical_payload(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _payload_hash(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_payload(payload).encode("utf-8")).hexdigest()


@dataclass
class ApprovalRequest:
    approval_id: str
    created_at: str
    expires_at: str
    action_name: str
    payload_hash: str
    correlation_id: str
    status: str = STATUS_PENDING


class ApprovalManager:
    def __init__(self):
        self._requests: Dict[str, ApprovalRequest] = {}

    def create_request(
        self,
        action_name: str,
        payload: Dict[str, Any],
        ttl_seconds: int = 300,
        correlation_id: Optional[str] = None,
    ) -> ApprovalRequest:
        now = _utc_now()
        expires = now + timedelta(seconds=max(1, int(ttl_seconds)))
        req = ApprovalRequest(
            approval_id=str(uuid.uuid4()),
            created_at=_iso(now),
            expires_at=_iso(expires),
            action_name=str(action_name),
            payload_hash=_payload_hash(payload),
            correlation_id=str(correlation_id or ""),
            status=STATUS_PENDING,
        )
        self._requests[req.approval_id] = req
        return req

    def grant(self, approval_id: str) -> bool:
        req = self._requests.get(approval_id)
        if req is None:
            return False
        self._expire_if_needed(req)
        if req.status != STATUS_PENDING:
            return False
        req.status = STATUS_GRANTED
        return True

    def deny(self, approval_id: str) -> bool:
        req = self._requests.get(approval_id)
        if req is None:
            return False
        self._expire_if_needed(req)
        if req.status != STATUS_PENDING:
            return False
        req.status = STATUS_DENIED
        return True

    def verify(self, approval_id: str, action_name: str, payload: Dict[str, Any]) -> bool:
        req = self._requests.get(approval_id)
        if req is None:
            return False
        self._expire_if_needed(req)
        if req.status != STATUS_GRANTED:
            return False
        if req.action_name != str(action_name):
            return False
        if req.payload_hash != _payload_hash(payload):
            return False
        return True

    def _expire_if_needed(self, req: ApprovalRequest) -> None:
        if req.status not in {STATUS_PENDING, STATUS_GRANTED}:
            return
        try:
            expires = datetime.fromisoformat(req.expires_at)
        except ValueError:
            req.status = STATUS_EXPIRED
            return
        if _utc_now() >= expires:
            req.status = STATUS_EXPIRED
