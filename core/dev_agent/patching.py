from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .models import PatchApplyResult, PatchInspection


class PatchError(RuntimeError):
    """Raised for invalid or unsafe patch operations."""


@dataclass
class _Hunk:
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    lines: List[str]


@dataclass
class _FilePatch:
    old_path: str
    new_path: str
    hunks: List[_Hunk]


_HUNK_RE = re.compile(
    r"^@@ -(?P<old_start>\d+)(?:,(?P<old_count>\d+))? \+(?P<new_start>\d+)(?:,(?P<new_count>\d+))? @@"
)


class PatchManager:
    def __init__(self, repo_root: str, core_dir_name: str = "core"):
        self.repo_root = os.path.abspath(repo_root)
        self.core_dir_name = core_dir_name.strip("/\\")
        self.core_root = os.path.join(self.repo_root, self.core_dir_name)
        self.patches_dir = os.path.join(self.core_root, ".patches")
        os.makedirs(self.patches_dir, exist_ok=True)

    def patch_path(self, patch_id: str) -> str:
        safe_patch_id = re.sub(r"[^A-Za-z0-9._-]+", "_", patch_id)
        return os.path.join(self.patches_dir, f"{safe_patch_id}.diff")

    def write_patch(self, patch_id: str, patch_text: str) -> str:
        if "\x00" in patch_text:
            raise PatchError("Binary patch payloads are not allowed.")
        inspection = self.inspect_patch_text(patch_text)
        if not inspection.is_valid:
            raise PatchError("; ".join(inspection.validation_errors or ["Invalid patch"]))
        path = self.patch_path(patch_id)
        with open(path, "w", encoding="utf-8") as file_obj:
            file_obj.write(patch_text)
        return path

    def inspect_patch_file(self, patch_id: str) -> PatchInspection:
        path = self.patch_path(patch_id)
        if not os.path.exists(path):
            raise PatchError(f"Patch file not found: {patch_id}")
        with open(path, "r", encoding="utf-8") as file_obj:
            patch_text = file_obj.read()
        return self.inspect_patch_text(patch_text)

    def inspect_patch_text(self, patch_text: str) -> PatchInspection:
        inspection = PatchInspection(affected_files=[])
        if not patch_text.strip():
            inspection.validation_errors.append("Patch is empty.")
            return inspection

        if self._contains_binary_patch_marker(patch_text):
            inspection.has_binary_diff = True
            inspection.validation_errors.append("Binary patches are not allowed.")
            return inspection

        try:
            affected_files = self._extract_paths_from_diff(patch_text)
        except PatchError as error:
            inspection.validation_errors.append(str(error))
            return inspection
        if not affected_files:
            inspection.validation_errors.append("No patch targets found in unified diff.")
            return inspection

        unique_paths: List[str] = []
        seen = set()
        for rel_path in affected_files:
            if rel_path in seen:
                continue
            seen.add(rel_path)
            unique_paths.append(rel_path)
            abs_path = os.path.abspath(os.path.join(self.repo_root, rel_path))
            if not self._is_within(self.repo_root, abs_path):
                inspection.touches_outside_repo = True
                inspection.validation_errors.append(f"Path outside repo root: {rel_path}")
            if not self._is_within(self.core_root, abs_path):
                inspection.touches_outside_core = True
        inspection.affected_files = unique_paths
        return inspection

    def apply_patch(self, patch_id: str) -> PatchApplyResult:
        patch_path = self.patch_path(patch_id)
        if not os.path.exists(patch_path):
            raise PatchError(f"Patch file not found: {patch_id}")

        with open(patch_path, "r", encoding="utf-8") as file_obj:
            patch_text = file_obj.read()
        inspection = self.inspect_patch_text(patch_text)
        if not inspection.is_valid:
            raise PatchError("; ".join(inspection.validation_errors or ["Invalid patch"]))

        if self._is_git_repo():
            return self._apply_with_git(patch_id, patch_path, inspection)
        return self._apply_with_python(patch_id, patch_text, inspection)

    def _apply_with_git(
        self, patch_id: str, patch_path: str, inspection: PatchInspection
    ) -> PatchApplyResult:
        try:
            check = subprocess.run(
                ["git", "apply", "--check", "--whitespace=nowarn", patch_path],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PatchError(f"git apply --check failed: {error}") from error
        if check.returncode != 0:
            message = (check.stderr or check.stdout or "").strip() or "git apply check failed"
            raise PatchError(message[:2000])

        try:
            apply_run = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", patch_path],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise PatchError(f"git apply failed: {error}") from error
        if apply_run.returncode != 0:
            message = (apply_run.stderr or apply_run.stdout or "").strip() or "git apply failed"
            raise PatchError(message[:2000])

        return PatchApplyResult(
            patch_id=patch_id,
            success=True,
            method="git-apply",
            affected_files=inspection.affected_files,
            message="Patch applied with git apply.",
        )

    def _apply_with_python(
        self, patch_id: str, patch_text: str, inspection: PatchInspection
    ) -> PatchApplyResult:
        file_patches = self._parse_unified_diff(patch_text)
        if not file_patches:
            raise PatchError("No file patches found for python applier.")

        for file_patch in file_patches:
            self._apply_file_patch(file_patch)

        return PatchApplyResult(
            patch_id=patch_id,
            success=True,
            method="python-applier",
            affected_files=inspection.affected_files,
            message="Patch applied with built-in python patch applier.",
        )

    def _apply_file_patch(self, file_patch: _FilePatch):
        old_path = file_patch.old_path
        new_path = file_patch.new_path
        target_rel = new_path if new_path != "/dev/null" else old_path
        target_abs = self._safe_repo_target(target_rel)

        if old_path == "/dev/null":
            original_lines: List[str] = []
        else:
            old_abs = self._safe_repo_target(old_path)
            if not os.path.exists(old_abs):
                raise PatchError(f"Original file not found for patch: {old_path}")
            with open(old_abs, "r", encoding="utf-8", errors="strict") as file_obj:
                original_lines = file_obj.readlines()

        new_lines = self._apply_hunks(original_lines, file_patch.hunks, old_path)

        if new_path == "/dev/null":
            if os.path.exists(target_abs):
                os.remove(target_abs)
            return

        os.makedirs(os.path.dirname(target_abs), exist_ok=True)
        with open(target_abs, "w", encoding="utf-8") as file_obj:
            file_obj.writelines(new_lines)

    def _apply_hunks(self, original_lines: List[str], hunks: List[_Hunk], old_path: str) -> List[str]:
        output: List[str] = []
        cursor = 0
        for hunk in hunks:
            target_index = max(hunk.old_start - 1, 0)
            if target_index < cursor:
                raise PatchError(f"Overlapping hunks while applying patch to {old_path}")
            output.extend(original_lines[cursor:target_index])
            src_index = target_index

            for line in hunk.lines:
                if not line:
                    continue
                prefix = line[0]
                if prefix == "\\":
                    # "\ No newline at end of file" marker.
                    continue
                content = line[1:]
                if prefix == " ":
                    if src_index >= len(original_lines) or original_lines[src_index] != content:
                        raise PatchError(f"Patch context mismatch in {old_path}")
                    output.append(original_lines[src_index])
                    src_index += 1
                elif prefix == "-":
                    if src_index >= len(original_lines) or original_lines[src_index] != content:
                        raise PatchError(f"Patch removal mismatch in {old_path}")
                    src_index += 1
                elif prefix == "+":
                    output.append(content)
                else:
                    raise PatchError(f"Unsupported patch hunk line prefix: {prefix!r}")

            cursor = src_index

        output.extend(original_lines[cursor:])
        return output

    def _parse_unified_diff(self, patch_text: str) -> List[_FilePatch]:
        lines = patch_text.splitlines(keepends=True)
        i = 0
        file_patches: List[_FilePatch] = []

        while i < len(lines):
            line = lines[i]
            if line.startswith("diff --git "):
                i += 1
                continue
            if not line.startswith("--- "):
                i += 1
                continue

            old_path = self._normalize_patch_path(line[4:].strip())
            i += 1
            if i >= len(lines) or not lines[i].startswith("+++ "):
                raise PatchError("Malformed patch: missing +++ line.")
            new_path = self._normalize_patch_path(lines[i][4:].strip())
            i += 1

            hunks: List[_Hunk] = []
            while i < len(lines):
                current = lines[i]
                if current.startswith("diff --git ") or current.startswith("--- "):
                    break
                if current.startswith("@@ "):
                    hunk, i = self._parse_hunk(lines, i)
                    hunks.append(hunk)
                    continue
                i += 1

            file_patches.append(_FilePatch(old_path=old_path, new_path=new_path, hunks=hunks))

        return file_patches

    def _parse_hunk(self, lines: List[str], index: int) -> Tuple[_Hunk, int]:
        header = lines[index].rstrip("\n")
        match = _HUNK_RE.match(header)
        if not match:
            raise PatchError(f"Malformed hunk header: {header}")
        old_start = int(match.group("old_start"))
        old_count = int(match.group("old_count") or "1")
        new_start = int(match.group("new_start"))
        new_count = int(match.group("new_count") or "1")
        index += 1

        hunk_lines: List[str] = []
        while index < len(lines):
            line = lines[index]
            if line.startswith("@@ ") or line.startswith("--- ") or line.startswith("diff --git "):
                break
            if line and line[0] in {" ", "+", "-", "\\"}:
                hunk_lines.append(line)
                index += 1
                continue
            break

        return (
            _Hunk(
                old_start=old_start,
                old_count=old_count,
                new_start=new_start,
                new_count=new_count,
                lines=hunk_lines,
            ),
            index,
        )

    def _extract_paths_from_diff(self, patch_text: str) -> List[str]:
        paths: List[str] = []
        for raw_line in patch_text.splitlines():
            if raw_line.startswith("+++ "):
                path = self._normalize_patch_path(raw_line[4:].strip())
                if path != "/dev/null":
                    self._ensure_patch_path_safe(path)
                    paths.append(path)
            elif raw_line.startswith("--- "):
                path = self._normalize_patch_path(raw_line[4:].strip())
                if path != "/dev/null":
                    self._ensure_patch_path_safe(path)
                    paths.append(path)
        return paths

    def _contains_binary_patch_marker(self, patch_text: str) -> bool:
        for line in patch_text.splitlines():
            # Match actual diff metadata lines only, not added/removed content lines.
            if line == "GIT binary patch":
                return True
            if line.startswith("Binary files "):
                return True
        return False

    def _normalize_patch_path(self, raw_path: str) -> str:
        path = raw_path.split("\t", 1)[0].strip()
        if path.startswith("a/") or path.startswith("b/"):
            path = path[2:]
        return path

    def _ensure_patch_path_safe(self, rel_path: str):
        if not rel_path:
            raise PatchError("Patch contains an empty file path.")
        if rel_path.startswith("/"):
            raise PatchError(f"Absolute paths are not allowed in patches: {rel_path}")
        normalized = os.path.normpath(rel_path)
        if normalized.startswith(".."):
            raise PatchError(f"Paths escaping the repo are not allowed: {rel_path}")
        if "\x00" in rel_path:
            raise PatchError("NUL bytes are not allowed in patch paths.")

    def _safe_repo_target(self, rel_path: str) -> str:
        self._ensure_patch_path_safe(rel_path)
        abs_path = os.path.abspath(os.path.join(self.repo_root, rel_path))
        if not self._is_within(self.repo_root, abs_path):
            raise PatchError(f"Patch path escapes repo root: {rel_path}")
        return abs_path

    def _is_git_repo(self) -> bool:
        if os.path.isdir(os.path.join(self.repo_root, ".git")):
            return True
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0 and "true" in (result.stdout or "").lower()

    @staticmethod
    def _is_within(root: str, target: str) -> bool:
        try:
            common = os.path.commonpath([os.path.abspath(root), os.path.abspath(target)])
        except ValueError:
            return False
        return common == os.path.abspath(root)
