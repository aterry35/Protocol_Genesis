from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


DEV_AGENT_STATE_VERSION = 1


@dataclass
class PatchInspection:
    affected_files: List[str]
    has_binary_diff: bool = False
    touches_outside_repo: bool = False
    touches_outside_core: bool = False
    validation_errors: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.validation_errors and not self.has_binary_diff and not self.touches_outside_repo


@dataclass
class PatchApplyResult:
    patch_id: str
    success: bool
    method: str
    affected_files: List[str]
    message: str


@dataclass
class TestRunSummary:
    success: bool
    command_results: List[Dict[str, object]]

    def format_text(self) -> str:
        if not self.command_results:
            return "No tests were executed."
        lines: List[str] = []
        for result in self.command_results:
            name = str(result.get("name", "command"))
            status = "PASS" if result.get("success") else "FAIL"
            code = result.get("returncode")
            lines.append(f"- {name}: {status} (code={code})")
        return "\n".join(lines)


@dataclass
class DevAgentResponse:
    text: str
    patch_id: Optional[str] = None
    changed_files: Optional[List[str]] = None
    test_summary: Optional[TestRunSummary] = None


@dataclass
class FileOp:
    type: str  # "write" | "delete"
    path: str
    content: Optional[str] = None
