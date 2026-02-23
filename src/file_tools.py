import logging
import os
import subprocess
from typing import Iterable, List, Optional

from constants import MAX_FILE_RESULTS

logger = logging.getLogger(__name__)


class FileTools:
    def __init__(
        self,
        allowed_roots: Optional[Iterable[str]] = None,
        max_results: int = MAX_FILE_RESULTS,
    ):
        home = os.path.expanduser("~")
        default_roots = [
            os.path.join(home, "Documents"),
            os.path.join(home, "Downloads"),
            os.path.join(home, "Desktop"),
        ]

        roots = list(allowed_roots) if allowed_roots else default_roots
        self.allowed_roots = [
            os.path.abspath(os.path.expanduser(path))
            for path in roots
            if os.path.isdir(os.path.abspath(os.path.expanduser(path)))
        ]
        if not self.allowed_roots:
            self.allowed_roots = [home]

        self.max_results = max(1, max_results)
        self.denied_dir_names = {".ssh", ".gnupg", ".aws", ".kube", ".config"}
        self.denied_prefixes = [
            os.path.join(home, "Library", "Keychains"),
            os.path.join(home, "Library", "Passwords"),
        ]

    def _deduplicate_paths(self, values: Iterable[str]) -> List[str]:
        seen = set()
        output = []
        for value in values:
            normalized = os.path.abspath(value)
            if normalized not in seen:
                output.append(normalized)
                seen.add(normalized)
        return output

    def _is_within(self, path: str, root: str) -> bool:
        try:
            return os.path.commonpath([path, root]) == root
        except ValueError:
            return False

    def is_path_allowed(self, path: str) -> bool:
        abs_path = os.path.abspath(path)
        if not any(self._is_within(abs_path, root) for root in self.allowed_roots):
            return False

        path_parts = set(abs_path.split(os.sep))
        if self.denied_dir_names.intersection(path_parts):
            return False

        for denied_prefix in self.denied_prefixes:
            denied_prefix_abs = os.path.abspath(denied_prefix)
            if self._is_within(abs_path, denied_prefix_abs):
                return False
        return True

    def _search_with_mdfind(self, filename: str) -> List[str]:
        matches: List[str] = []
        for root in self.allowed_roots:
            try:
                result = subprocess.run(
                    [
                        "mdfind",
                        "-onlyin",
                        root,
                        f"kMDItemFSName == '{filename}'",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if result.returncode != 0:
                    continue
                for raw_path in result.stdout.splitlines():
                    candidate = raw_path.strip()
                    if candidate and self.is_path_allowed(candidate):
                        matches.append(candidate)
            except OSError as error:
                logger.warning("mdfind unavailable or failed: %s", error)
                break
        return self._deduplicate_paths(matches)

    def _search_with_walk(self, filename: str) -> List[str]:
        matches: List[str] = []
        for search_root in self.allowed_roots:
            for root, dirs, files in os.walk(search_root):
                dirs[:] = [d for d in dirs if d not in self.denied_dir_names]
                if filename in files:
                    candidate = os.path.join(root, filename)
                    if self.is_path_allowed(candidate):
                        matches.append(candidate)
                        if len(matches) >= self.max_results:
                            return self._deduplicate_paths(matches)
        return self._deduplicate_paths(matches)

    def find_file(self, filename: str) -> List[str]:
        """
        Searches for a file only inside allowed roots and blocks sensitive paths.
        """
        cleaned = filename.strip()
        if not cleaned:
            return []

        matches = self._search_with_mdfind(cleaned)
        if not matches:
            matches = self._search_with_walk(cleaned)
        return matches[: self.max_results]
