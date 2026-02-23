from __future__ import annotations

import difflib
import os
import shutil
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Set


DEFAULT_STAGING_ROOTS = ("core", "roles", "src")


class StagingWorkspaceError(RuntimeError):
    """Raised for unsafe or invalid staging workspace operations."""


@dataclass
class StagingWorkspace:
    workspace_root: str
    staging_root: str
    include_roots: Sequence[str]


def prepare_staging_workspace(
    *,
    repo_root: str,
    workspace_root: str,
    include_roots: Sequence[str] = DEFAULT_STAGING_ROOTS,
) -> StagingWorkspace:
    repo_root = os.path.abspath(repo_root)
    workspace_root = os.path.abspath(workspace_root)
    staging_root = os.path.join(workspace_root, "staging")

    if os.path.exists(workspace_root):
        shutil.rmtree(workspace_root)
    os.makedirs(staging_root, exist_ok=True)

    for rel_root in include_roots:
        rel_root = _normalize_rel_root(rel_root)
        src_path = _safe_join(repo_root, rel_root)
        dst_path = _safe_join(staging_root, rel_root)
        if not os.path.exists(src_path):
            continue
        if os.path.isdir(src_path):
            shutil.copytree(
                src_path,
                dst_path,
                dirs_exist_ok=True,
                ignore=_copytree_ignore_for_root(rel_root),
            )
        else:
            os.makedirs(os.path.dirname(dst_path), exist_ok=True)
            shutil.copy2(src_path, dst_path)

    return StagingWorkspace(
        workspace_root=workspace_root,
        staging_root=staging_root,
        include_roots=tuple(include_roots),
    )


def apply_structured_edits_to_staging(
    *,
    staging_root: str,
    edit_plan: Dict[str, object],
    allowed_roots: Sequence[str] = DEFAULT_STAGING_ROOTS,
) -> List[str]:
    allowed_roots = tuple(_normalize_rel_root(root) for root in allowed_roots)
    touched: List[str] = []

    writes = edit_plan.get("writes", [])
    if writes is None:
        writes = []
    if not isinstance(writes, list):
        raise StagingWorkspaceError("Structured edit plan field `writes` must be a list.")
    for item in writes:
        if not isinstance(item, dict):
            raise StagingWorkspaceError("Each `writes` entry must be an object.")
        rel_path = item.get("path")
        content = item.get("content")
        if not isinstance(rel_path, str) or not rel_path.strip():
            raise StagingWorkspaceError("Each `writes` entry requires a non-empty string `path`.")
        if not isinstance(content, str):
            raise StagingWorkspaceError(f"Write target `{rel_path}` is missing string `content`.")
        rel_path = _normalize_rel_path(rel_path)
        _assert_allowed_rel_path(rel_path, allowed_roots)
        abs_path = _safe_join(staging_root, rel_path)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "w", encoding="utf-8") as file_obj:
            file_obj.write(content)
        touched.append(rel_path)

    deletes = edit_plan.get("deletes", [])
    if deletes is None:
        deletes = []
    if not isinstance(deletes, list):
        raise StagingWorkspaceError("Structured edit plan field `deletes` must be a list.")
    for rel_path in deletes:
        if not isinstance(rel_path, str) or not rel_path.strip():
            raise StagingWorkspaceError("Each `deletes` entry must be a non-empty string path.")
        rel_path = _normalize_rel_path(rel_path)
        _assert_allowed_rel_path(rel_path, allowed_roots)
        abs_path = _safe_join(staging_root, rel_path)
        if os.path.isdir(abs_path):
            raise StagingWorkspaceError(f"Directory deletion is not supported: {rel_path}")
        if os.path.exists(abs_path):
            os.remove(abs_path)
        touched.append(rel_path)

    return touched


def generate_unified_diff_between_trees(
    *,
    source_root: str,
    staging_root: str,
    include_roots: Sequence[str] = DEFAULT_STAGING_ROOTS,
    max_file_bytes: int = 1_000_000,
) -> str:
    source_root = os.path.abspath(source_root)
    staging_root = os.path.abspath(staging_root)
    include_roots = tuple(_normalize_rel_root(root) for root in include_roots)

    rel_paths = _collect_union_paths(
        source_root=source_root,
        staging_root=staging_root,
        include_roots=include_roots,
    )

    diff_chunks: List[str] = []
    for rel_path in sorted(rel_paths):
        src_path = _safe_join(source_root, rel_path)
        dst_path = _safe_join(staging_root, rel_path)
        src_exists = os.path.exists(src_path)
        dst_exists = os.path.exists(dst_path)

        if _is_binary_file(src_path, max_file_bytes=max_file_bytes) or _is_binary_file(
            dst_path, max_file_bytes=max_file_bytes
        ):
            continue

        src_lines = _read_text_lines(src_path)
        dst_lines = _read_text_lines(dst_path)
        if src_lines == dst_lines:
            continue

        raw_diff_lines = list(
            difflib.unified_diff(
                src_lines,
                dst_lines,
                fromfile=f"a/{rel_path}",
                tofile=f"b/{rel_path}",
                # Input lines already include trailing newlines (splitlines keepends=True).
                # Using lineterm="\n" here can double-terminate hunk lines, which yields
                # blank unprefixed lines and corrupts patches for git apply.
                lineterm="",
            )
        )
        diff_lines = [_ensure_single_trailing_newline(line) for line in raw_diff_lines]
        if not diff_lines:
            continue
        diff_chunks.append(_format_git_compatible_unified_diff(rel_path, diff_lines, src_exists, dst_exists))

    return "".join(diff_chunks)


def _collect_union_paths(
    *,
    source_root: str,
    staging_root: str,
    include_roots: Sequence[str],
) -> Set[str]:
    paths: Set[str] = set()
    for rel_root in include_roots:
        paths.update(_walk_files(_safe_join(source_root, rel_root), source_root))
        paths.update(_walk_files(_safe_join(staging_root, rel_root), staging_root))
    return paths


def _walk_files(root_path: str, tree_root: str) -> Set[str]:
    collected: Set[str] = set()
    if not os.path.exists(root_path):
        return collected
    if os.path.isfile(root_path):
        rel_path = os.path.relpath(root_path, tree_root).replace("\\", "/")
        collected.add(rel_path)
        return collected

    for current_root, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [
            d
            for d in dirnames
            if d not in {"__pycache__", ".state", ".patches", ".audit"}
        ]
        for filename in filenames:
            if filename.endswith((".pyc", ".pyo")):
                continue
            if filename == ".gitkeep":
                rel_parent = os.path.relpath(current_root, tree_root).replace("\\", "/")
                if rel_parent.startswith("core/.state") or rel_parent.startswith("core/.patches") or rel_parent.startswith("core/.audit"):
                    continue
            abs_path = os.path.join(current_root, filename)
            rel_path = os.path.relpath(abs_path, tree_root).replace("\\", "/")
            collected.add(rel_path)
    return collected


def _read_text_lines(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8", errors="strict") as file_obj:
        return file_obj.read().splitlines(keepends=True)


def _is_binary_file(path: str, *, max_file_bytes: int) -> bool:
    if not os.path.exists(path):
        return False
    if not os.path.isfile(path):
        return False
    try:
        if os.path.getsize(path) > max_file_bytes:
            return True
        with open(path, "rb") as file_obj:
            head = file_obj.read(8192)
    except OSError:
        return True
    if b"\x00" in head:
        return True
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _copytree_ignore_for_root(rel_root: str):
    rel_root = rel_root.replace("\\", "/")

    def _ignore(path: str, names: List[str]) -> Set[str]:
        ignored: Set[str] = set()
        if "__pycache__" in names:
            ignored.add("__pycache__")
        for name in names:
            if name.endswith((".pyc", ".pyo")):
                ignored.add(name)

        normalized_path = path.replace("\\", "/")
        if normalized_path.endswith("/core") or normalized_path.endswith("/core/"):
            for name in (".patches", ".audit", ".state"):
                if name in names:
                    ignored.add(name)
        return ignored

    return _ignore


def _format_git_compatible_unified_diff(
    rel_path: str,
    diff_lines: List[str],
    src_exists: bool,
    dst_exists: bool,
) -> str:
    if len(diff_lines) < 2:
        return "".join(diff_lines)

    output: List[str] = [f"diff --git a/{rel_path} b/{rel_path}\n"]

    if not src_exists and dst_exists:
        output.append("new file mode 100644\n")
        diff_lines[0] = "--- /dev/null\n"
        diff_lines[1] = f"+++ b/{rel_path}\n"
    elif src_exists and not dst_exists:
        output.append("deleted file mode 100644\n")
        diff_lines[0] = f"--- a/{rel_path}\n"
        diff_lines[1] = "+++ /dev/null\n"
    else:
        diff_lines[0] = f"--- a/{rel_path}\n"
        diff_lines[1] = f"+++ b/{rel_path}\n"

    output.extend(diff_lines)
    if output and not output[-1].endswith("\n"):
        output[-1] = output[-1] + "\n"
    return "".join(output)


def _ensure_single_trailing_newline(line: str) -> str:
    if line.endswith("\n"):
        return line
    return line + "\n"


def _normalize_rel_root(rel_root: str) -> str:
    rel_root = (rel_root or "").strip().replace("\\", "/").strip("/")
    if not rel_root:
        raise StagingWorkspaceError("Empty staging root is not allowed.")
    if rel_root.startswith(".."):
        raise StagingWorkspaceError(f"Invalid staging root: {rel_root}")
    return rel_root


def _normalize_rel_path(rel_path: str) -> str:
    rel_path = rel_path.strip().replace("\\", "/")
    normalized = os.path.normpath(rel_path).replace("\\", "/")
    if normalized == "." or not normalized:
        raise StagingWorkspaceError("Empty edit path is not allowed.")
    if normalized.startswith("../") or normalized == ".." or normalized.startswith("/"):
        raise StagingWorkspaceError(f"Edit path escapes staging root: {rel_path}")
    return normalized


def _assert_allowed_rel_path(rel_path: str, allowed_roots: Sequence[str]):
    for root in allowed_roots:
        if rel_path == root or rel_path.startswith(root + "/"):
            return
    raise StagingWorkspaceError(
        f"Edit path is outside allowed staging roots ({', '.join(allowed_roots)}): {rel_path}"
    )


def _safe_join(base_root: str, rel_path: str) -> str:
    abs_path = os.path.abspath(os.path.join(base_root, rel_path))
    base_root = os.path.abspath(base_root)
    try:
        common = os.path.commonpath([base_root, abs_path])
    except ValueError as error:
        raise StagingWorkspaceError(f"Invalid path join: {rel_path}") from error
    if common != base_root:
        raise StagingWorkspaceError(f"Path escapes base root: {rel_path}")
    return abs_path
