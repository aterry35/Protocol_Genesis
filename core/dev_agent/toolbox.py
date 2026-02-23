from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional

from .models import TestRunSummary
from .patching import PatchManager


@dataclass
class CommandResult:
    name: str
    command: List[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def success(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class DevAgentToolbox:
    def __init__(self, repo_root: str):
        self.repo_root = os.path.abspath(repo_root)
        self.core_root = os.path.join(self.repo_root, "core")
        self.patch_manager = PatchManager(repo_root=self.repo_root)

    def list_core_tree(self, *, max_entries: int = 200) -> List[str]:
        items: List[str] = []
        for current_root, dirnames, filenames in os.walk(self.core_root):
            dirnames.sort()
            filenames.sort()
            rel_root = os.path.relpath(current_root, self.repo_root)
            for dirname in dirnames:
                rel_path = os.path.join(rel_root, dirname).replace("\\", "/")
                items.append(rel_path + "/")
                if len(items) >= max_entries:
                    return items
            for filename in filenames:
                rel_path = os.path.join(rel_root, filename).replace("\\", "/")
                items.append(rel_path)
                if len(items) >= max_entries:
                    return items
        return items

    def read_file(self, repo_relative_path: str, *, max_bytes: int = 80_000) -> str:
        abs_path = self._repo_path(repo_relative_path)
        if not os.path.exists(abs_path):
            raise FileNotFoundError(repo_relative_path)
        if os.path.getsize(abs_path) > max_bytes:
            raise ValueError(f"File too large for Dev Agent read: {repo_relative_path}")
        with open(abs_path, "r", encoding="utf-8", errors="replace") as file_obj:
            return file_obj.read()

    def write_core_file(self, repo_relative_path: str, content: str):
        abs_path = self._repo_path(repo_relative_path)
        if not self._is_within(self.core_root, abs_path):
            raise PermissionError("Dev Agent may only write files directly under core/ via write_core_file().")
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "w", encoding="utf-8") as file_obj:
            file_obj.write(content)

    def git_status(self) -> str:
        result = self._run_command(
            name="git status",
            command=["git", "status", "--short"],
            timeout_seconds=10,
        )
        if result.returncode != 0:
            return self._format_command_error(result)
        text = (result.stdout or "").strip()
        return text or "(clean working tree)"

    def git_diff_stat(self, paths: Optional[List[str]] = None) -> str:
        command = ["git", "diff", "--stat"]
        if paths:
            command.extend(paths)
        result = self._run_command(name="git diff --stat", command=command, timeout_seconds=10)
        if result.returncode != 0:
            return self._format_command_error(result)
        text = (result.stdout or "").strip()
        return text or "(no unstaged diff)"

    def run_core_tests(self, *, include_pytest_if_present: bool = True) -> TestRunSummary:
        command_results = []
        unittest_result = self._run_command(
            name="python -m unittest discover (core)",
            command=[sys.executable, "-m", "unittest", "discover", "-s", "core/tests"],
            timeout_seconds=45,
        )
        command_results.append(self._command_result_payload(unittest_result))

        if include_pytest_if_present and shutil.which("pytest"):
            pytest_result = self._run_command(
                name="pytest core/tests",
                command=["pytest", "core/tests", "-q"],
                timeout_seconds=45,
            )
            command_results.append(self._command_result_payload(pytest_result))

        success = all(bool(item.get("success")) for item in command_results)
        return TestRunSummary(success=success, command_results=command_results)

    def write_patch_file(self, patch_id: str, patch_text: str) -> str:
        return self.patch_manager.write_patch(patch_id, patch_text)

    def inspect_patch_file(self, patch_id: str):
        return self.patch_manager.inspect_patch_file(patch_id)

    def apply_patch_file(self, patch_id: str):
        return self.patch_manager.apply_patch(patch_id)

    def read_patch_text(self, patch_id: str, *, max_bytes: int = 200_000) -> str:
        patch_path = self.patch_manager.patch_path(patch_id)
        if not os.path.exists(patch_path):
            raise FileNotFoundError(f"Patch file not found: {patch_id}")
        if os.path.getsize(patch_path) > max_bytes:
            raise ValueError(f"Patch file too large to preview safely: {patch_id}")
        with open(patch_path, "r", encoding="utf-8", errors="replace") as file_obj:
            return file_obj.read()

    def summarize_patch_file(self, patch_id: str, *, max_hunks: int = 40) -> Dict[str, object]:
        inspection = self.patch_manager.inspect_patch_file(patch_id)
        patch_text = self.read_patch_text(patch_id)

        additions = 0
        removals = 0
        hunk_headers: List[str] = []
        file_headers: List[str] = []
        for line in patch_text.splitlines():
            if line.startswith("diff --git "):
                file_headers.append(line)
                continue
            if line.startswith("@@ "):
                if len(hunk_headers) < max_hunks:
                    hunk_headers.append(line)
                continue
            if line.startswith("+++ ") or line.startswith("--- "):
                continue
            if line.startswith("+"):
                additions += 1
            elif line.startswith("-"):
                removals += 1

        patch_path = self.patch_manager.patch_path(patch_id)
        return {
            "patch_id": patch_id,
            "patch_path": os.path.relpath(patch_path, self.repo_root).replace("\\", "/"),
            "affected_files": inspection.affected_files,
            "touches_outside_core": inspection.touches_outside_core,
            "touches_outside_repo": inspection.touches_outside_repo,
            "is_valid": inspection.is_valid,
            "validation_errors": list(inspection.validation_errors),
            "has_binary_diff": inspection.has_binary_diff,
            "additions": additions,
            "removals": removals,
            "hunk_headers": hunk_headers,
            "diff_file_headers": file_headers[: max_hunks],
            "line_count": len(patch_text.splitlines()),
        }

    def _run_command(self, *, name: str, command: List[str], timeout_seconds: int) -> CommandResult:
        # Whitelist enforcement: only allow specific read/test commands.
        self._assert_command_allowed(command)
        try:
            completed = subprocess.run(
                command,
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=timeout_seconds,
            )
            return CommandResult(
                name=name,
                command=command,
                returncode=completed.returncode,
                stdout=(completed.stdout or "")[:12_000],
                stderr=(completed.stderr or "")[:12_000],
                timed_out=False,
            )
        except subprocess.TimeoutExpired as error:
            return CommandResult(
                name=name,
                command=command,
                returncode=124,
                stdout=((error.stdout or "") if isinstance(error.stdout, str) else "")[:12_000],
                stderr=((error.stderr or "") if isinstance(error.stderr, str) else "")[:12_000],
                timed_out=True,
            )
        except OSError as error:
            return CommandResult(
                name=name,
                command=command,
                returncode=1,
                stdout="",
                stderr=str(error),
                timed_out=False,
            )

    def _assert_command_allowed(self, command: List[str]):
        if not command:
            raise PermissionError("Empty command is not allowed.")
        allowed = False
        if command[:2] == ["git", "status"]:
            allowed = command == ["git", "status", "--short"]
        elif command[:2] == ["git", "diff"]:
            allowed = len(command) >= 3 and command[2] == "--stat"
        elif len(command) >= 5 and command[0] == sys.executable and command[1:5] == ["-m", "unittest", "discover", "-s"]:
            allowed = len(command) == 6 and command[5] == "core/tests"
        elif command[:2] == ["pytest", "core/tests"]:
            allowed = command in (["pytest", "core/tests"], ["pytest", "core/tests", "-q"])
        elif command[:2] == ["ruff", "check"]:
            allowed = True
        elif command[:2] == ["black", "--check"]:
            allowed = True

        if not allowed:
            raise PermissionError(f"Command not in Dev Agent whitelist: {' '.join(command)}")

    def _repo_path(self, repo_relative_path: str) -> str:
        if not repo_relative_path:
            raise ValueError("Empty repo path.")
        normalized = os.path.normpath(repo_relative_path)
        if normalized.startswith("..") or os.path.isabs(normalized):
            raise PermissionError("Path escapes repo root.")
        abs_path = os.path.abspath(os.path.join(self.repo_root, normalized))
        if not self._is_within(self.repo_root, abs_path):
            raise PermissionError("Path escapes repo root.")
        return abs_path

    @staticmethod
    def _is_within(root: str, target: str) -> bool:
        try:
            return os.path.commonpath([os.path.abspath(root), os.path.abspath(target)]) == os.path.abspath(root)
        except ValueError:
            return False

    @staticmethod
    def _command_result_payload(result: CommandResult) -> dict:
        summary = result.stdout.strip() or result.stderr.strip()
        summary_lines = summary.splitlines()
        short_summary = "\n".join(summary_lines[:8])[:2000]
        return {
            "name": result.name,
            "command": result.command,
            "returncode": result.returncode,
            "success": result.success,
            "timed_out": result.timed_out,
            "summary": short_summary,
        }

    @staticmethod
    def _format_command_error(result: CommandResult) -> str:
        detail = (result.stderr or result.stdout or "").strip()
        if not detail:
            detail = f"command failed with code {result.returncode}"
        return f"{result.name}: {detail[:500]}"
