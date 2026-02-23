from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Iterable, Optional


class DevAgentAuditLog:
    def __init__(self, core_root: str):
        self.core_root = os.path.abspath(core_root)
        self.audit_dir = os.path.join(self.core_root, ".audit")
        self.audit_file = os.path.join(self.audit_dir, "dev_agent_audit.jsonl")
        os.makedirs(self.audit_dir, exist_ok=True)

    def log(
        self,
        *,
        chat_id: Optional[int],
        user_id: Optional[int],
        action_type: str,
        affected_files: Optional[Iterable[str]] = None,
        patch_id: Optional[str] = None,
        result: str,
        details: Optional[str] = None,
    ):
        event = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "chat_id": chat_id,
            "user_id": user_id,
            "action_type": action_type,
            "affected_files": list(affected_files or []),
            "patch_id": patch_id,
            "result": result,
        }
        if details:
            event["details"] = details[:1000]
        with open(self.audit_file, "a", encoding="utf-8") as file_obj:
            file_obj.write(json.dumps(event) + "\n")

